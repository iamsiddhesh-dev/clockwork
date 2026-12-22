"""The routes that answer 202: what each queues, and that each job is safe to
run twice.

"Twice" means the way it happens: the work is done and saved, then the worker
dies before it can close the job, its lease runs out and the next attempt
starts from the top (`killed_before_closing`).
"""

import time
from types import SimpleNamespace
from unittest.mock import patch

from litellm.exceptions import RateLimitError

from clockwork.context import run_context
from clockwork.db import as_user
from clockwork.repo import accounts, jobs
from clockwork.schemas import BatchFitScores, ImportedProfile, PostingScore
from clockwork.sources import ADAPTERS
from clockwork.sources.base import RawOpportunity
from clockwork.sources.verify import Verification
from clockwork.tools.batch_a import draft_reply, log_message
from tests.integration.test_money_writes import quote_draft
from tests.integration.test_requested import PASSING, RequestedTest

SCORER = "clockwork.tools.sourcing.invoke_model"
WRITER = "clockwork.tools.pitching.invoke_model"
QUOTER = "clockwork.tools.money.invoke_model"
REPLIER = "clockwork.tools.batch_a.invoke_model"
READER = "clockwork.importer.invoke_model"
VERIFY = "clockwork.sources.checking.verify_url"


class AsyncTest(RequestedTest):
    def queue(self, path: str, body: dict | None = None) -> str:
        res = self.post(path, json=body)
        self.assertEqual(res.status_code, 202, res.text)
        run_id = res.json()["run_id"]
        self.assertEqual(self.run_of(run_id)["status"], "running")
        return run_id

    def killed_before_closing(self) -> None:
        """Run the queued job, lose the worker before it closes it, and free
        the lease so the next drain takes it again."""
        with patch("clockwork.repo.jobs.succeed", side_effect=PASSING):
            with self.assertRaises(type(PASSING)):
                self.drain()
        self.db.execute(
            "update job set lease_until = now() - interval '1 second' where user_id = %s "
            "and status = 'leased'",
            [self.me],
        )

    def finished(self, run_id: str) -> dict:
        run = self.run_of(run_id)
        self.assertEqual(run["status"], "completed", run["error"])
        return run

    def result(self, run_id: str) -> dict:
        """What a screen reads off the run's stream."""
        answers = [s["payload"]["result"] for s in self.steps(run_id) if "result" in s["payload"]]
        return answers[-1]

    def opportunity(self, user: str, **values) -> str:
        values = {"external_id": f"x{len(self.rows('opportunity', user_id=user))}"} | values
        return self.insert("opportunity", user_id=user, **values)


class PitchTest(AsyncTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam")
        self.lead = self.opportunity(
            self.me, title="Build it", status="scored", fit_score=80, fit_evidence={}
        )
        self.path = f"/opportunities/{self.lead}/pitch"

    def cards(self) -> list[dict]:
        return self.rows("approval", user_id=self.me, action_type="send_pitch")

    def test_the_route_answers_before_the_model_is_called(self):
        with patch(WRITER, side_effect=AssertionError("called in the request")):
            run = self.queue(self.path)
        with patch(WRITER, return_value="Hello"):
            self.drain()
        self.assertIn("Drafted a pitch for “Build it”", self.finished(run)["outcome"])
        [card] = self.cards()
        self.assertEqual(str(card["run_id"]), run)
        self.assertEqual(self.result(run), {"approval_id": str(card["id"])})

    def test_run_twice_queues_one_pitch_and_one_follow_up(self):
        run = self.queue(self.path)
        with patch(WRITER, return_value="Hello"):
            self.killed_before_closing()
        with patch(WRITER, side_effect=AssertionError("wrote a second")):
            self.drain()
        self.assertIn("Drafted a pitch", self.finished(run)["outcome"])
        self.assertEqual(len(self.cards()), 1)
        self.assertEqual(len(self.rows("task", user_id=self.me)), 1)

    def test_a_pitch_drafted_meanwhile_leaves_one(self):
        """The agent drafts one while this job's model writes."""
        def slow_model(*_, **__):
            self.approval(self.me, "send_pitch", opportunity_id=self.lead, body="theirs")
            return "mine"

        run = self.queue(self.path)
        with patch(WRITER, slow_model):
            self.drain()
        self.assertEqual(len(self.cards()), 1)
        self.assertIn("already a pitch", self.finished(run)["outcome"])

    def test_a_posting_that_closed_is_refused_at_once_or_by_the_job(self):
        run = self.queue(self.path)
        self.db.execute("update opportunity set link_status = 'gone' where id = %s", [self.lead])
        with patch(WRITER, side_effect=AssertionError("paid for a dead posting")):
            self.drain()
        self.assertIn("No pitch drafted: this posting is gone", self.finished(run)["outcome"])
        res = self.post(self.path)
        self.assertEqual(res.status_code, 400)
        self.assertIn("gone", res.json()["detail"])

    def test_without_a_profile_it_is_refused_at_once(self):
        self.db.execute("delete from profile where user_id = %s", [self.me])
        self.assertEqual(self.post(self.path).status_code, 400)
        self.assertEqual(self.rows("job", user_id=self.me), [])


class QuoteTest(AsyncTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam")
        _, self.deal = self.conversation(self.me)

    def test_run_twice_writes_one_quote(self):
        run = self.queue(f"/deals/{self.deal}/quote")
        with patch(QUOTER, quote_draft):
            self.killed_before_closing()
        with patch(QUOTER, side_effect=AssertionError("priced it twice")):
            self.drain()
        self.assertIn("Priced the deal at USD 600.0", self.finished(run)["outcome"])
        quote = self.row("quote", user_id=self.me)
        card = self.row("approval", user_id=self.me)
        self.assertEqual(
            self.result(run),
            {"approval_id": str(card["id"]), "quote_id": str(quote["id"]),
             "total": 600.0, "currency": "USD"},
        )

    def test_a_deal_quoted_meanwhile_is_an_outcome_not_a_failure(self):
        run = self.queue(f"/deals/{self.deal}/quote")
        self.quote(self.me, self.deal, status="sent")
        with patch(QUOTER, side_effect=AssertionError("priced a quoted deal")):
            self.drain()
        self.assertIn("No quote drafted", self.finished(run)["outcome"])
        self.assertEqual(len(self.rows("quote", user_id=self.me)), 1)


class WorkspaceTest(AsyncTest):
    """The work on the workspace as a whole: leads, links and the profile."""

    def test_clicks_at_once_follow_one_run(self):
        """Each click claims its own key first, which holds the workspace row
        against deletion, and only then asks for the lock on it."""
        lock, find = accounts.lock, jobs.run_in_progress

        def dawdles_then_locks(*a, **kw):
            time.sleep(0.1)  # long enough for every click to claim its key
            lock(*a, **kw)

        def looks_then_dawdles(*a, **kw):
            found = find(*a, **kw)
            time.sleep(0.1)  # and for every click to look
            return found

        keys = iter("abcd")
        with patch("clockwork.repo.accounts.lock", dawdles_then_locks), \
                patch("clockwork.repo.jobs.run_in_progress", looks_then_dawdles):
            answers = self.at_once(*[
                lambda: self.post("/opportunities/sync", headers={"Idempotency-Key": next(keys)})
            ] * 4)
        self.assertEqual([a.status_code for a in answers], [202] * 4)
        self.assertEqual(len({a.json()["run_id"] for a in answers}), 1)
        self.assertEqual(len(self.rows("job", user_id=self.me)), 1)

    def test_fetching_twice_keeps_one_of_each_posting_and_its_score(self):
        items = [RawOpportunity(external_id="a", title="one", body="b"),
                 RawOpportunity(external_id="b", title="two", body="b")]
        feeds = [patch.object(ADAPTERS["hacker_news"], "fetch", return_value=items),
                 patch.object(ADAPTERS["remoteok"], "fetch", side_effect=RuntimeError("feed down")),
                 patch.object(ADAPTERS["remotive"], "fetch", return_value=[])]
        for feed in feeds:
            feed.start()
            self.addCleanup(feed.stop)
        run = self.queue("/opportunities/sync")
        self.killed_before_closing()
        self.db.execute("update opportunity set fit_score = 70 where user_id = %s", [self.me])
        self.drain()
        self.assertIn("Found 2 postings", self.finished(run)["outcome"])
        self.assertEqual(
            [o["fit_score"] for o in self.rows("opportunity", user_id=self.me)], [70, 70]
        )
        report = self.result(run)
        self.assertEqual(report["total"], 2)
        self.assertEqual({s["kind"] for s in report["sources"] if not s["ok"]}, {"remoteok"})

    def test_checking_links_twice_records_them_once_each(self):
        lead = self.opportunity(self.me, url="https://a.example/1")
        live = Verification(status="live", note="open", final_url="https://a.example/1")
        run = self.queue("/opportunities/verify", {"limit": 5, "force": True})
        with patch(VERIFY, return_value=live):
            self.killed_before_closing()
            self.drain()
        self.assertEqual(self.finished(run)["outcome"], "Checked 1 link — 1 live")
        self.assertEqual(self.row("opportunity", id=lead)["link_status"], "live")
        self.assertEqual(self.result(run)["checked"], 1)

    def test_reading_links_saves_nothing_to_the_profile(self):
        self.insert("profile", user_id=self.me, name="Sam")
        gathered = SimpleNamespace(
            blocks=["x"], read=["GitHub"], skipped=[], items=[], github_url="g", site_url=None,
            text=lambda: "x",
        )
        extracted = SimpleNamespace(structured_output=ImportedProfile(
            title="Developer", headline="Builds things", skills=["Python"], highlights=[],
        ))
        with patch("clockwork.importer.gather", side_effect=AssertionError("read in the request")):
            run = self.queue("/profile/import", {"github": "octo"})
        with patch("clockwork.importer.gather", return_value=gathered), \
                patch(READER, return_value=extracted):
            self.killed_before_closing()
            self.drain()
        self.finished(run)
        self.assertEqual(self.result(run)["profile"]["title"], "Developer")
        self.assertIsNone(self.row("profile", user_id=self.me)["title"])

    def test_the_same_links_follow_one_read_and_others_get_their_own(self):
        first = self.queue("/profile/import", {"github": "octo"})
        self.assertEqual(self.queue("/profile/import", {"github": "octo"}), first)
        self.assertNotEqual(self.queue("/profile/import", {"github": "cat"}), first)

    def test_scoring_without_a_profile_is_refused_at_once(self):
        res = self.post("/opportunities/score", json={})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.rows("job", user_id=self.me), [])


class ScoreTest(AsyncTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam", skills="{python}")
        for n in range(9):
            self.opportunity(self.me, title=f"python {n}", body="python work")
        no_wait = patch("clockwork.tools.sourcing.SECONDS_BETWEEN_BATCHES", 0)
        no_wait.start()
        self.addCleanup(no_wait.stop)
        self.calls: list[int] = []

    def model(self, *failures):
        """Scores whatever it is asked to, except that call n raises
        `failures[n]` when that is an exception."""
        def invoke(role, prompt, **_):
            call = len(self.calls)
            asked = prompt.count("POSTING ")
            self.calls.append(asked)
            if call < len(failures) and failures[call] is not None:
                raise failures[call]
            return SimpleNamespace(structured_output=BatchFitScores(scores=[
                PostingScore(posting=n + 1, score=40, rationale="r", evidence=[], concerns=[])
                for n in range(asked)
            ]))

        return patch(SCORER, invoke)

    def scored(self) -> int:
        return sum(o["fit_score"] is not None for o in self.rows("opportunity", user_id=self.me))

    def score(self, limit: int = 7) -> str:
        with patch(SCORER, side_effect=AssertionError("called in the request")):
            return self.queue("/opportunities/score", {"limit": limit})

    def test_a_run_says_how_far_it_is_and_what_came_of_it(self):
        run = self.score()
        with self.model():
            self.drain()
        self.assertEqual(self.finished(run)["outcome"], "Scored 7 against your profile")
        self.assertEqual(
            [s["rationale"] for s in self.steps(run) if s["kind"] == "decision"],
            ["Picked 7 postings to score", "Scored 5 of 7", "Scored 7 of 7",
             "Scored 7 against your profile"],
        )
        self.assertEqual(
            self.result(run),
            {"scored": 7, "failed": 0, "fit_scores": [40] * 7,
             "skipped": {"dead_link": 0, "under_budget": 0, "no_overlap": 0}},
        )

    def test_run_twice_pays_for_nothing_twice_and_takes_no_second_lot(self):
        run = self.score()
        with self.model():
            self.killed_before_closing()
            self.drain()
        self.assertEqual(self.calls, [5, 2])
        self.assertEqual(self.scored(), 7)
        self.assertEqual(self.finished(run)["outcome"], "Scored 7 against your profile")

    def test_a_passing_failure_resumes_at_the_batch_that_failed(self):
        run = self.score()
        with self.model(None, PASSING):
            [report] = self.drain()
            self.assertEqual((report["status"], self.scored()), ("queued", 5))
            self.hurry()
            self.drain()
        self.assertEqual(self.calls, [5, 2, 2])
        self.assertEqual(self.result(run)["scored"], 7)

    def test_a_spent_quota_finishes_with_what_there_is(self):
        limited = RateLimitError("slow down", llm_provider="p", model="m")
        limited.litellm_response_headers = {"retry-after": "3600"}
        run = self.score()
        with self.model(None, limited):
            self.drain()
        self.assertIn("Scored 5 against your profile, 2 failed", self.finished(run)["outcome"])

    def test_the_last_attempt_keeps_what_it_got(self):
        run = self.score()
        self.db.execute("update job set attempts = max_attempts - 1 where user_id = %s", [self.me])
        with self.model(None, PASSING):
            self.drain()
        self.assertEqual((self.finished(run)["status"], self.scored()), ("completed", 5))

    def test_a_bad_batch_leaves_the_rest(self):
        run = self.score()
        with self.model(ValueError("bad output")):
            self.drain()
        self.assertEqual((self.result(run)["scored"], self.result(run)["failed"]), (2, 5))


class FakeAgent:
    """Stands in for the orchestrator: does what `act` says with the real tools."""

    def __init__(self, act):
        self.act = act

    def __call__(self, **_):
        return self.act


class MessageRunTest(AsyncTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam")
        self.thread, _ = self.conversation(self.me)
        model = patch("clockwork.agent.get_model", return_value=SimpleNamespace(usage=lambda: []))
        model.start()
        self.addCleanup(model.stop)

    def agent(self, act):
        return patch("clockwork.agent.Agent", FakeAgent(act))

    def say(self) -> str:
        return self.queue(f"/threads/{self.thread}/messages", {"body": "Can you start?"})

    def cards(self) -> list[dict]:
        return self.rows("approval", user_id=self.me, action_type="send_email")

    def answer(self, prompt: str) -> str:
        log_message(self.thread, "outbound", "Noted")
        draft_reply(self.thread)
        draft_reply(self.thread)  # a model asking twice
        return "Drafted a reply."

    def test_the_agent_works_on_the_run_the_route_opened(self):
        run = self.say()
        with self.agent(self.answer), patch(REPLIER, return_value="Yes"):
            self.drain()
        done = self.finished(run)
        self.assertEqual(done["outcome"], "Drafted a reply.")
        self.assertEqual(len(self.rows("agent_run", user_id=self.me)), 1)
        [card] = self.cards()
        self.assertEqual(str(card["run_id"]), run)

    def test_run_twice_drafts_one_reply_and_logs_once(self):
        run = self.say()
        with self.agent(self.answer), patch(REPLIER, return_value="Yes"):
            self.killed_before_closing()
        with self.agent(self.answer), patch(REPLIER, side_effect=AssertionError("drafted again")):
            self.drain()
        self.finished(run)
        self.assertEqual(len(self.cards()), 1)
        outbound = self.rows("message", thread_id=self.thread, direction="outbound")
        self.assertEqual(len(outbound), 1)

    def test_a_later_message_gets_its_own_reply(self):
        with self.agent(self.answer), patch(REPLIER, return_value="Yes"):
            self.say()
            self.drain()
            self.say()
            self.drain()
        self.assertEqual(len(self.cards()), 2)

    def test_a_rate_limit_is_waited_out_and_the_run_stays_open(self):
        run = self.say()

        def limited(prompt):
            raise PASSING

        with self.agent(limited):
            [report] = self.drain()
        self.assertEqual(report["status"], "queued")
        self.assertEqual(self.run_of(run)["status"], "running")
        self.hurry()
        with self.agent(self.answer), patch(REPLIER, return_value="Yes"):
            self.drain()
        self.finished(run)

    def test_a_run_that_fails_for_good_keeps_the_message(self):
        run = self.say()

        def broken(prompt):
            raise ValueError("bug")

        with self.agent(broken):
            self.drain()
        self.assertEqual(self.run_of(run)["status"], "failed")
        self.assertEqual(len(self.rows("message", thread_id=self.thread)), 1)

    def test_outside_a_run_every_draft_is_a_new_one(self):
        with as_user(self.me), run_context(user_id=self.me, run_id=None), \
                patch(REPLIER, return_value="Yes"):
            draft_reply(self.thread)
            draft_reply(self.thread)
        self.assertEqual(len(self.cards()), 2)
