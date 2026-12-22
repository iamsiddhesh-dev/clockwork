"""When the models run out: who may spend the last of a day, what waits, what
is done without a model, and what is not asked twice."""

from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from psycopg import OperationalError
from psycopg.types.json import Jsonb

from clockwork import models, worker
from clockwork.context import current_spending, run_context, spending
from clockwork.db import as_user
from clockwork.llm import capacity
from clockwork.llm.errors import ProvidersUnavailable
from clockwork.llm.providers import Budget, Candidate
from clockwork.repo import opportunities
from clockwork.schemas import ExtractedRequirements, ImportedProfile
from clockwork.tools.batch_a import extract_requirements
from tests.integration.base import DatabaseTest
from tests.integration.test_async_routes import (
    QUOTER,
    READER,
    REPLIER,
    SCORER,
    WRITER,
    AsyncTest,
)
from tests.integration.test_llm_capacity import CapacityTest
from tests.scripted import agent_model, asks_for, call, says

#: A wait nobody should sit through, and one worth sitting through.
ALL_DAY = ProvidersUnavailable("spent", 3600, ("groq/x (day's requests used up)",))
A_MOMENT = ProvidersUnavailable("busy", 60)


class KeptBackTest(CapacityTest):
    def keep(self, share: float):
        return self.db.execute(
            "select * from llm_reserve(%s, %s, %s, 0, 95, %s, p_keep => %s)",
            [self.name, Jsonb(self.limits), self.zone, self.now, share],
        ).fetchone()

    def test_work_that_can_wait_stops_with_a_share_of_the_day_left(self):
        self.limits = {"requests_day": 100}
        self.assertEqual([self.keep(0.3)["granted"] for _ in range(71)], [True] * 70 + [False])
        refused = self.keep(0.3)
        self.assertEqual(refused["reason"], "requests_day kept back")
        # Until the trickle has brought it back to 31.
        self.assertAlmostEqual(refused["wait_seconds"], 864, delta=0.01)
        self.assertEqual(self.granted(31), [True] * 30 + [False])
        self.assertEqual(self.reserve()["reason"], "requests_day spent")

    def test_a_day_that_starts_at_midnight_is_waited_for_until_midnight(self):
        self.limits, self.zone = {"requests_day": 10}, "UTC"
        self.granted(7)
        refused = self.keep(0.3)
        midnight = self.now.replace(hour=0, minute=0, second=0, microsecond=0)
        until = 86400 - (self.now - midnight).total_seconds()
        self.assertAlmostEqual(refused["wait_seconds"], until, delta=0.01)

    def test_minute_limits_are_not_held_back(self):
        self.limits = {"requests_minute": 10}
        self.assertEqual([self.keep(0.3)["granted"] for _ in range(10)], [True] * 10)

    def test_holding_back_never_rules_a_request_out(self):
        self.limits = {"requests_day": 2}
        # 90% of two leaves less than one request, which no wait would mend.
        self.assertTrue(self.keep(0.9)["granted"])

    def test_the_share_goes_by_the_kind_of_work(self):
        budget = Budget(self.name, requests_day=10)
        for _ in range(7):
            self.assertTrue(capacity.reserve(budget, 0).granted)
        with spending("batch"):
            self.assertFalse(capacity.reserve(budget, 0).granted)
        with spending("scheduled"):
            self.assertTrue(capacity.reserve(budget, 0).granted)
        self.assertTrue(capacity.reserve(budget, 0).granted)
        with spending("scheduled"):  # one left, and one in ten is not its to take
            self.assertFalse(capacity.reserve(budget, 0).granted)
        self.assertTrue(capacity.reserve(budget, 0).granted)


class DeferralTest(AsyncTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam")
        self.lead = self.opportunity(self.me, title="Build it", status="new")

    def job(self) -> dict:
        return self.row("job", user_id=self.me)

    def test_a_wait_for_a_model_costs_no_attempt(self):
        run = self.queue(f"/opportunities/{self.lead}/pitch")
        with patch(WRITER, side_effect=ALL_DAY):
            for _ in range(8):
                [report] = self.drain()
                self.assertEqual(report["status"], "queued")
                self.hurry()
        job = self.job()
        self.assertEqual((job["attempts"], job["max_attempts"]), (8, 13))
        with patch(WRITER, return_value="Hello"):
            self.drain()
        self.finished(run)

    def test_the_run_says_it_is_waiting_and_for_how_long(self):
        run = self.queue(f"/opportunities/{self.lead}/pitch")
        with patch(WRITER, side_effect=ALL_DAY):
            [report] = self.drain()
        self.assertGreaterEqual(report["retry_in_seconds"], 3600)
        step = self.steps(run)[-1]
        self.assertEqual(step["kind"], "decision")
        self.assertIn("in about 60 minutes", step["payload"]["waiting"])
        self.assertIn("day's requests used up", step["rationale"])
        self.assertEqual(self.run_of(run)["status"], "running")

    def test_a_job_that_has_waited_too_long_starts_spending_attempts(self):
        self.queue(f"/opportunities/{self.lead}/pitch")
        self.db.execute(
            "update job set created_at = now() - interval '49 hours' where user_id = %s", [self.me]
        )
        with patch(WRITER, side_effect=ALL_DAY):
            self.drain()
        self.assertEqual(self.job()["max_attempts"], 5)

    def test_other_passing_failures_still_spend_them(self):
        self.queue(f"/opportunities/{self.lead}/pitch")
        with patch(WRITER, side_effect=OperationalError("gone")):
            self.drain()
        self.assertEqual(self.job()["max_attempts"], 5)

    def test_each_kind_of_job_spends_its_own_share(self):
        seen = {}

        def spy(job):
            seen[job["kind"]] = current_spending()
            return {"outcome": None}

        kinds = {
            name: worker.Kind(spy, 1, 10, spends=kind.spends)
            for name, kind in worker.KINDS.items()
        }
        for name in ("score_opportunities", "payment_check", "scheduled_run", "draft_pitch"):
            self.insert("job", user_id=self.me, kind=name)
        with patch.dict(worker.KINDS, kinds):
            self.drain()
        self.assertEqual(seen, {
            "score_opportunities": "batch", "payment_check": "scheduled",
            "scheduled_run": "scheduled", "draft_pitch": "waiting",
        })


class ReminderTest(AsyncTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam")
        _, deal = self.conversation(self.me)
        self.bill = self.invoice(self.me, deal, status="sent", payment_terms="Net 14")

    def chase(self) -> str:
        return self.queue(f"/invoices/{self.bill}/chase")

    def cards(self) -> list[dict]:
        return self.rows("approval", user_id=self.me)

    def test_no_model_for_a_while_and_the_standard_wording_waits_for_approval(self):
        run = self.chase()
        with patch(QUOTER, side_effect=ALL_DAY):
            self.drain()
        self.assertIn("standard wording", self.finished(run)["outcome"])
        [card] = self.cards()
        self.assertEqual(card["status"], "pending")
        self.assertIn("not written by AI", card["rationale"])
        body = card["payload"]["body"]
        for said in ("INV-0001", "1,200.50", "2026-01-10", "Dana", "Sam"):
            self.assertIn(said, body)
        # The first reminder assumes it was missed: no talk of terms.
        self.assertNotIn("Net 14", body)
        self.assertIn(
            "standard reminder was used", " ".join(s["rationale"] for s in self.steps(run))
        )

    def test_the_wording_follows_the_ladder(self):
        self.db.execute("update invoice set chase_count = 5 where id = %s", [self.bill])
        self.chase()
        with patch(QUOTER, side_effect=ALL_DAY):
            self.drain()
        body = self.cards()[0]["payload"]["body"]
        self.assertIn("on hold", body)
        self.assertIn("The agreed terms are Net 14.", body)

    def test_a_short_wait_is_waited_for(self):
        run = self.chase()
        with patch(QUOTER, side_effect=A_MOMENT):
            [report] = self.drain()
        self.assertEqual(report["status"], "queued")
        self.assertEqual(self.cards(), [])
        self.hurry()
        with patch(QUOTER, return_value="Hi Dana, a gentle nudge."):
            self.drain()
        self.assertNotIn("standard wording", self.finished(run)["outcome"])


class KeywordScoreTest(AsyncTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam", skills="{python,django,redis,docker}")
        self.one = self.opportunity(self.me, title="python", body="work")
        self.all = self.opportunity(self.me, title="python django", body="redis and docker")

    def lead(self, lead: str) -> dict:
        return self.row("opportunity", id=lead)

    def score(self) -> str:
        run = self.queue("/opportunities/score", {"limit": 10})
        with patch(SCORER, side_effect=ALL_DAY):
            self.drain()
        return run

    def test_placed_by_the_skills_named_and_never_high(self):
        run = self.score()
        self.assertEqual(
            (self.lead(self.one)["fit_score"], self.lead(self.all)["fit_score"]), (20, 40)
        )
        row = self.lead(self.all)
        self.assertEqual(row["fit_evidence"]["method"], "keywords")
        self.assertIn("Not AI-scored", row["fit_rationale"])
        self.assertEqual(self.run_of(run)["status"], "running")
        said = [s["rationale"] for s in self.steps(run) if s["kind"] == "decision"]
        self.assertTrue(said[-2].startswith("Scored 2 postings by keyword only, not AI-scored"))

    def test_it_still_counts_as_unscored_and_is_never_auto_pitched(self):
        self.score()
        with as_user(self.me), worker.connection() as conn:
            left = opportunities.unscored(conn, user_id=self.me, limit=10)
            best = opportunities.best_unpitched(conn, user_id=self.me, min_score=0, limit=10)
        self.assertEqual({str(r["id"]) for r in left}, {self.one, self.all})
        self.assertEqual(best, [])
        stats = self.call("GET", "/opportunities/stats").json()
        self.assertEqual(stats["to_score"], 2)

    def test_a_pitch_from_one_says_the_score_was_not_the_models(self):
        self.score()
        self.queue(f"/opportunities/{self.all}/pitch")
        with patch(WRITER, return_value="Hello"):
            self.drain()
        card = self.row("approval", user_id=self.me)
        self.assertIn("Keyword match, not AI-scored: 40/100", card["rationale"])


class ImportTest(AsyncTest):
    REPOS = [
        {"title": "a", "summary": "A", "tags": ["Python"], "source": "GitHub", "url": "u/a"},
        {"title": "b", "summary": "B", "tags": ["Go"], "source": "GitHub", "url": "u/b"},
        {"title": "c", "summary": "C", "tags": ["Python"], "source": "GitHub", "url": "u/c"},
    ]

    def gathered(self, items: list[dict]):
        from clockwork.importer import Gathered

        return patch("clockwork.importer.gather", return_value=Gathered(
            blocks=["read"], read=["GitHub @sam"], items=items,
            github_url="https://github.com/sam",
        ))

    def test_the_repositories_are_listed_without_a_model(self):
        run = self.queue("/profile/import", {"github": "sam"})
        with self.gathered(self.REPOS), patch(READER, side_effect=ALL_DAY):
            self.drain()
        self.assertIn("not summarised", self.finished(run)["outcome"])
        found = self.result(run)
        self.assertFalse(found["summarised"])
        self.assertEqual(found["profile"]["skills"], ["Python", "Go"])
        self.assertEqual([h["title"] for h in found["profile"]["highlights"]], ["a", "b", "c"])

    def test_with_nothing_to_list_it_waits(self):
        run = self.queue("/profile/import", {"website": "sam.dev"})
        with self.gathered([]), patch(READER, side_effect=ALL_DAY):
            [report] = self.drain()
        self.assertEqual(report["status"], "queued")
        with self.gathered([]), patch(
            READER, return_value=SimpleNamespace(structured_output=ImportedProfile())
        ):
            self.hurry()
            self.drain()
        self.assertTrue(self.result(run)["summarised"])


class CheckInTest(AsyncTest):
    """A check-in opens its own run, which a wait must not leave failed."""

    def test_the_run_stays_open_while_it_waits(self):
        self.insert("profile", user_id=self.me, name="Sam")
        thread, _ = self.conversation(self.me)
        self.insert(
            "task", user_id=self.me, kind="follow_up", subject_type="thread", subject_id=thread,
            due_at="2026-01-01T00:00:00Z", idempotency_key=str(uuid4()),
        )
        script = (asks_for(call("draft_reply", {"thread_id": thread})), says("Nudged."))
        with agent_model(ALL_DAY, *script), patch(REPLIER, return_value="Still there?"):
            [report] = self.drain()
            self.assertEqual(report["status"], "queued")
            run = self.row("agent_run", user_id=self.me)
            self.assertEqual((run["status"], run["error"]), ("running", None))
            self.assertIn("waiting", self.steps(run["id"])[-1]["payload"])
            self.hurry()
            self.drain()
        self.assertEqual(self.row("agent_run", user_id=self.me)["status"], "completed")


class CacheTest(DatabaseTest):
    FAKE = Candidate("groq", "groq/cache-test", (1.0, 2.0), Budget("unused"))

    def setUp(self):
        super().setUp()
        self.thread, _ = self.conversation(self.me)
        self.insert(
            "message", user_id=self.me, thread_id=self.thread, direction="inbound", body="An app?"
        )
        self.asked = 0
        # Both lists: the conversation holds a stranger's words (intake form).
        for chains in (models.CHAINS, models.EMAIL_CHAINS):
            chain = patch.dict(chains, {models.Role.EXTRACTOR: (self.FAKE,)})
            chain.start()
            self.addCleanup(chain.stop)
        model = patch("clockwork.ledger.get_model", return_value=SimpleNamespace(
            complete=self.complete
        ))
        model.start()
        self.addCleanup(model.stop)
        self.answer = {"intent": "an app"}

    def complete(self, *_, **__):
        from clockwork.llm.client import Reply

        self.asked += 1
        return Reply(
            "", [call("ExtractedRequirements", self.answer)], "stop", 10, 5, candidate=self.FAKE
        )

    def extract(self, user: str | None = None, thread: str | None = None) -> dict:
        with run_context(user_id=user or self.me, run_id=None):
            return extract_requirements(thread or self.thread)

    def test_the_same_question_is_asked_once(self):
        first = self.extract()
        self.assertEqual(self.extract(), first)
        self.assertEqual(self.asked, 1)
        self.assertEqual(len(self.rows("token_ledger", user_id=self.me)), 1)
        self.assertEqual(ExtractedRequirements.model_validate(first).intent, "an app")

    def test_a_new_message_is_a_new_question(self):
        self.extract()
        self.insert(
            "message", user_id=self.me, thread_id=self.thread, direction="inbound", body="Soon?"
        )
        self.extract()
        self.assertEqual(self.asked, 2)

    def test_an_old_answer_or_one_from_a_model_since_dropped_is_not_used(self):
        self.extract()
        self.db.execute(
            "update llm_cache set created_at = now() - interval '8 days' where user_id = %s",
            [self.me],
        )
        self.extract()
        self.assertEqual(self.asked, 2)
        self.db.execute(
            "update llm_cache set model_id = 'groq/gone' where user_id = %s", [self.me]
        )
        self.extract()
        self.assertEqual(self.asked, 3)

    def test_it_is_each_workspaces_own(self):
        self.extract()
        theirs, _ = self.conversation(self.other)
        self.insert(
            "message", user_id=self.other, thread_id=theirs, direction="inbound", body="An app?"
        )
        self.extract(self.other, theirs)
        self.assertEqual(self.asked, 2)
        self.assertEqual(len(self.rows("llm_cache", user_id=self.me)), 1)

    def test_the_trace_says_no_request_was_made(self):
        run = self.insert("agent_run", user_id=self.me, trigger_type="manual")
        from clockwork.context import event_sequence

        with event_sequence(), run_context(user_id=self.me, run_id=run):
            extract_requirements(self.thread)
            extract_requirements(self.thread)
        said = [r["rationale"] for r in self.db.execute(
            "select rationale from agent_event where run_id = %s order by seq", [run]
        ).fetchall()]
        self.assertEqual(said, [
            "extractor model · groq/cache-test", "extractor model · cached groq/cache-test",
        ])

    def test_upkeep_forgets_old_answers(self):
        self.extract()
        self.db.execute(
            "update llm_cache set created_at = now() - interval '8 days' where user_id = %s",
            [self.me],
        )
        worker.drain(0)
        self.assertEqual(self.rows("llm_cache", user_id=self.me), [])
