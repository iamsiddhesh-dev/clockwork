"""The work no route shows directly: the scheduler, sourcing, the agent's tools
and the run record. Models and feeds are faked; the database is real."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from psycopg import OperationalError

from clockwork import db, worker
from clockwork.context import run_context
from clockwork.ledger import (
    StructuredOutputError,
    invoke_model,
    record_usage,
    resolve_role,
    spent_today_usd,
)
from clockwork.models import Role
from clockwork.repo import NotFound
from clockwork.runs import manual_run
from clockwork.schemas import BatchFitScores, LeadScore, PostingScore
from clockwork.sources import ADAPTERS, sync_sources
from clockwork.sources.base import RawOpportunity
from clockwork.sources.checking import verify_opportunities
from clockwork.sources.verify import Verification
from clockwork.tools.batch_a import get_thread, qualify_lead, recall
from clockwork.tools.money import chase_payment_for
from clockwork.tools.sourcing import ProfileMissingError, choose_unscored, score_in_batches
from tests.integration.test_reads import ReadTest, ago, ahead
from tests.scripted import ScriptedModel, says


@contextmanager
def as_user(user: str):
    with run_context(user_id=user, run_id=None):
        yield


def agent_that(outcome="looked", error=None, then=None):
    def run_agent(trigger):
        if then:
            then(trigger)
        if error:
            raise error
        return SimpleNamespace(id="run", status="completed", outcome=outcome)

    return patch("clockwork.scheduler.run_agent", run_agent)


class SchedulerTest(ReadTest):
    """Scheduled tasks, run through the job queue as /clock/advance does."""

    def status(self, task: str) -> dict:
        return self.row("task", id=task)

    def tick(self, user: str | None = None) -> list[dict]:
        return worker.drain(600, user_id=user or self.me).ran

    def job_of(self, task: str) -> dict:
        return self.db.execute(
            "select * from job where payload->>'task_id' = %s", [task]
        ).fetchone()

    def runnable(self, job: dict) -> None:
        """Skip the backoff a failed attempt waits out."""
        self.db.execute("update job set run_after = now() where id = %s", [job["id"]])

    def test_only_due_tasks_of_this_workspace_fire(self):
        due = self.task(self.me, "follow_up", ago(hours=1))
        later = self.task(self.me, "follow_up", ahead(days=2))
        theirs = self.task(self.other, "follow_up", ago(hours=1))
        with agent_that():
            fired = self.tick()
        self.assertEqual([f["task_id"] for f in fired], [due])
        self.assertEqual(self.status(due)["status"], "done")
        self.assertEqual(self.status(due)["attempts"], 1)
        self.assertEqual(self.status(later)["status"], "pending")
        self.assertEqual(self.status(theirs)["status"], "pending")

    def test_due_is_judged_on_each_workspaces_own_clock(self):
        mine = self.task(self.me, "follow_up", ahead(days=2))
        theirs = self.task(self.other, "follow_up", ahead(days=2))
        self.app_setting(self.me, clock_offset_seconds=3 * 86400)
        # Every workspace at once, as the worker promotes; rolled back, so
        # the stack's own tasks are left as they were.
        with self.db.transaction(force_rollback=True):
            self.db.execute("select promote_due_tasks()")
            queued = {r["payload"]["task_id"] for r in self.db.execute(
                "select payload from job where user_id in (%s, %s)", [self.me, self.other]
            )}
        self.assertEqual(queued, {mine})
        self.assertIsNone(self.job_of(theirs))

    def test_a_task_becomes_a_job_of_the_kind_that_runs_it(self):
        follow = self.task(self.me, "follow_up", ago(hours=1))
        chase = self.task(self.me, "invoice_chase", ago(hours=1), subject_type="invoice")
        with patch("clockwork.worker.KINDS", {}):  # promote, run nothing
            self.tick()
        self.assertEqual(self.job_of(follow)["kind"], "scheduled_run")
        self.assertEqual(self.job_of(chase)["kind"], "payment_check")
        self.assertEqual(self.status(follow)["status"], "running")

    def test_a_claimed_task_is_not_fired_twice(self):
        task = self.task(self.me, "follow_up", ago(hours=1))
        with agent_that():
            results = self.at_once(lambda: self.tick(), lambda: self.tick())
        self.assertEqual(sorted(len(r) for r in results), [0, 1])
        self.assertEqual(self.status(task)["attempts"], 1)
        self.assertEqual(self.job_of(task)["attempts"], 1)

    def test_a_task_rearmed_by_its_own_run_stays_pending(self):
        task = self.task(self.me, "follow_up", ago(hours=1))
        later = datetime.now(timezone.utc) + timedelta(days=4)

        def rearm(_):
            self.db.execute(
                "update task set due_at = %s, status = 'pending' where id = %s", [later, task]
            )

        with agent_that(then=rearm):
            self.tick()
        self.assertEqual(self.status(task)["status"], "pending")

    def test_failures_are_retried_only_when_they_are_passing_ones(self):
        task = self.task(self.me, "follow_up", ago(hours=1))
        with agent_that(error=OperationalError("gone")):
            result = self.tick()[0]
        job = self.job_of(task)
        self.assertEqual((result["status"], job["status"]), ("queued", "queued"))
        self.assertGreater(job["run_after"], datetime.now(timezone.utc) + timedelta(seconds=4))
        self.assertEqual(self.tick(), [], "nothing runs before its backoff is over")

        self.runnable(job)
        with agent_that(error=ValueError("broken")):
            self.tick()
        job = self.job_of(task)
        self.assertEqual((job["status"], job["attempts"]), ("dead", 2))
        self.assertIn("ValueError: broken", job["last_error"])
        # The task waits on its job; the job holds the failure.
        self.assertEqual(self.status(task)["status"], "running")

    def test_the_last_attempt_gives_up(self):
        task = self.task(self.me, "follow_up", ago(hours=1))
        with agent_that(error=OperationalError("gone")):
            self.tick()
        self.db.execute("update job set attempts = max_attempts - 1, run_after = now() where payload->>'task_id' = %s", [task])
        with agent_that(error=OperationalError("gone")):
            result = self.tick()[0]
        self.assertEqual((result["status"], self.job_of(task)["status"]), ("dead", "dead"))

    def test_a_retried_dead_job_runs_its_task(self):
        task = self.task(self.me, "follow_up", ago(hours=1))
        with agent_that(error=ValueError("broken")):
            self.tick()
        job = self.job_of(task)
        self.assertEqual(self.post(f"/jobs/{job['id']}/retry").status_code, 200)
        with agent_that():
            result = self.tick()[0]
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(self.status(task)["status"], "done")

    def test_a_job_for_a_task_that_moved_on_does_nothing(self):
        task = self.task(self.me, "follow_up", ago(hours=1))
        with patch("clockwork.worker.KINDS", {}):
            self.tick()
        self.db.execute("update task set status = 'pending', due_at = %s where id = %s", [ahead(days=3), task])
        with agent_that(error=AssertionError("must not run")):
            result = self.tick()[0]
        self.assertEqual((result["status"], result["run_status"]), ("succeeded", "skipped"))
        self.assertEqual(self.status(task)["status"], "pending")

    def test_a_pitch_that_never_went_out_has_nobody_to_follow_up(self):
        opp = self.opportunity(self.me, status="pitched")
        task = self.task(self.me, "follow_up", ago(hours=1), subject_type="opportunity",
                         subject_id=opp)
        result = self.tick()[0]
        self.assertEqual(result["run_status"], "skipped")
        self.assertEqual(self.status(task)["status"], "done")

    def test_an_approved_pitch_is_followed_up_on_its_thread(self):
        thread, deal = self.conversation(self.me)
        opp = self.opportunity(self.me, status="converted", deal_id=deal)
        self.task(self.me, "follow_up", ago(hours=1), subject_type="opportunity", subject_id=opp)
        prompts = []
        with agent_that(then=lambda t: prompts.append(t.prompt)):
            self.tick()
        self.assertIn(thread, prompts[0])

    def test_a_quote_decided_while_its_check_in_waited_is_not_chased(self):
        """The task became a job, which can wait hours for a model."""
        for decision in ("accepted", "declined"):
            _, deal = self.conversation(self.me)
            quote = self.quote(self.me, deal, status="sent")
            task = self.task(self.me, "quote_chase", ago(hours=1), subject_type="quote",
                             subject_id=quote)
            with patch("clockwork.worker.KINDS", {}):
                self.tick()
            self.assertEqual(self.post(f"/quotes/{quote}/{decision}").status_code, 200)
            with agent_that(error=AssertionError("must not run")):
                [result] = self.tick()
            self.assertEqual((result["status"], result["run_status"]), ("succeeded", "skipped"))
            self.assertEqual(self.status(task)["status"], "done")

    def test_a_check_in_moved_while_it_was_put_off_keeps_the_new_date(self):
        thread, _ = self.conversation(self.me)
        self.approval(self.me, "send_email", thread_id=thread, body="x")
        task = self.task(self.me, "follow_up", ago(hours=1), subject_id=thread)
        moved = ahead(days=9)

        def moved_meanwhile(*_, **__):
            self.db.execute(
                "update task set due_at = %s, status = 'pending' where id = %s", [moved, task])
            return True

        with patch("clockwork.scheduler._has_pending_reply", moved_meanwhile):
            self.tick()
        self.assertEqual(self.status(task)["due_at"].isoformat(), moved)

    def test_a_check_in_waits_while_a_reply_is_unapproved(self):
        thread, deal = self.conversation(self.me)
        quote = self.quote(self.me, deal, status="sent")
        self.approval(self.me, "send_email", thread_id=thread, body="x")
        follow = self.task(self.me, "follow_up", ago(hours=1), subject_id=thread)
        chase = self.task(self.me, "quote_chase", ago(hours=1), subject_type="quote",
                          subject_id=quote)
        results = self.tick()
        self.assertEqual([r["run_status"] for r in results], ["skipped", "skipped"])
        for task in (follow, chase):
            row = self.status(task)
            self.assertEqual(row["status"], "pending")
            self.assertGreater(row["due_at"], datetime.now(timezone.utc) + timedelta(days=2))

    def test_a_payment_check_runs_in_code_and_records_a_run(self):
        _, deal = self.conversation(self.me)
        invoice = self.invoice(self.me, deal, status="paid")
        task = self.task(self.me, "invoice_chase", ago(hours=1), subject_type="invoice",
                         subject_id=invoice)
        result = self.tick()[0]
        self.assertEqual(result["run_status"], "completed")
        self.assertIn("No reminder needed", result["outcome"])
        self.assertEqual(self.status(task)["status"], "done")
        run = self.row("agent_run", id=result["run_id"])
        self.assertEqual((run["trigger_type"], run["status"]), ("schedule", "completed"))


class FakeAdapter:
    def __init__(self, items=(), error=None):
        self.items, self.error = list(items), error

    def fetch(self, config):
        if self.error:
            raise self.error
        return self.items


def posting(external_id: str, title: str) -> RawOpportunity:
    return RawOpportunity(
        external_id=external_id, title=title, body="body", url="https://example.com/x",
        author="someone", posted_at=datetime(2026, 1, 2, tzinfo=timezone.utc), raw={"k": [1]},
    )


class SourcingTest(ReadTest):
    def setUp(self):
        super().setUp()
        self.enterContext(db.as_user(self.me))  # as the request that calls these

    def feeds(self, **adapters):
        return patch.dict(ADAPTERS, adapters)

    def test_sync_upserts_and_keeps_what_was_already_decided(self):
        feeds = {
            "hacker_news": FakeAdapter([posting("a", "one"), posting("b", "two")]),
            "remotive": FakeAdapter(error=RuntimeError("feed down")),
            "remoteok": FakeAdapter(),
        }
        with self.feeds(**feeds):
            report = sync_sources(self.me)
            self.db.execute(
                "update opportunity set fit_score = 70, status = 'dismissed' "
                "where user_id = %s and external_id = 'a'",
                [self.me],
            )
            feeds["hacker_news"].items = [posting("a", "one, edited")]
            sync_sources(self.me)

        self.assertEqual(report["total"], 2)
        self.assertEqual(
            {s["kind"]: s["ok"] for s in report["sources"]},
            {"hacker_news": True, "remotive": False, "remoteok": True},
        )
        kept = self.row("opportunity", user_id=self.me, external_id="a")
        self.assertEqual(
            (kept["title"], kept["fit_score"], kept["status"]), ("one, edited", 70, "dismissed")
        )
        self.assertEqual(kept["raw"], {"k": [1]})
        self.assertEqual(len(self.rows("opportunity", user_id=self.me)), 2)
        sources = {s["kind"]: s for s in self.rows("source", user_id=self.me)}
        self.assertEqual(sources["remotive"]["last_error"], "feed down")
        self.assertIsNone(sources["hacker_news"]["last_error"])
        self.assertIsNotNone(sources["hacker_news"]["last_fetched_at"])

    def test_verify_checks_unchecked_links_and_stores_the_answer(self):
        live = self.opportunity(self.me, url="https://a.example/1")
        gone = self.opportunity(self.me, url="https://b.example/2", status="scored")
        fresh = self.opportunity(self.me, url="https://c.example/3", link_status="live",
                                 link_checked_at=ago(minutes=5))
        dismissed = self.opportunity(self.me, status="dismissed")

        def check(url, client):
            status = "gone" if "b.example" in url else "live"
            return Verification(status=status, note="n", final_url=url)

        with patch("clockwork.sources.checking.verify_url", check):
            result = verify_opportunities(self.me)
        self.assertEqual(
            (result["checked"], result["live"], result["gone"], result["skipped"]), (2, 1, 1, 1)
        )
        self.assertEqual(self.row("opportunity", id=gone)["link_status"], "gone")
        self.assertEqual(self.row("opportunity", id=live)["link_note"], "n")
        self.assertIsNotNone(self.row("opportunity", id=live)["link_checked_at"])
        self.assertIsNone(self.row("opportunity", id=fresh)["link_note"])
        self.assertIsNone(self.row("opportunity", id=dismissed)["link_checked_at"])

    def test_a_never_checked_link_is_not_queued_behind_checked_ones(self):
        for n in range(3):
            self.opportunity(self.me, url=f"https://a.example/{n}", link_status="live",
                             link_checked_at=ago(minutes=n + 1))
        new = self.opportunity(self.me, url="https://a.example/new")
        with patch("clockwork.sources.checking.verify_url",
                   return_value=Verification(status="live", note="n")):
            result = verify_opportunities(self.me, limit=1)
        self.assertEqual(result["checked"], 1)
        self.assertEqual(self.row("opportunity", id=new)["link_note"], "n")

    def test_a_posting_without_a_link_is_left_as_it_was(self):
        bare = self.opportunity(self.me, url=None, link_status="live", link_note="seen")
        result = verify_opportunities(self.me, force=True)
        self.assertEqual(result["checked"], 0)
        self.assertEqual(self.row("opportunity", id=bare)["link_note"], "seen")

    def test_scoring_saves_onto_the_posting(self):
        with as_user(self.me):
            with self.assertRaises(ProfileMissingError):
                choose_unscored(5)
        self.insert("profile", user_id=self.me, name="Dana", skills="{python}")
        opp = self.opportunity(self.me, title="python work", body="python contract")
        scores = BatchFitScores(scores=[PostingScore(
            posting=1, score=40, rationale="fine", evidence=[], concerns=["c"],
        )])
        with patch("clockwork.tools.sourcing.invoke_model",
                   return_value=SimpleNamespace(structured_output=scores)), as_user(self.me):
            rows, _ = choose_unscored(5)
            score_in_batches(rows)
        self.assertEqual([r["id"] for r in rows], [opp])
        row = self.row("opportunity", id=opp)
        self.assertEqual((row["fit_score"], row["status"]), (40, "scored"))
        self.assertEqual(row["fit_evidence"]["concerns"][0], "c")


    def test_a_score_that_arrives_late_leaves_a_decided_lead_decided(self):
        """The model takes seconds, and the person may decide meanwhile."""
        self.insert("profile", user_id=self.me, name="Dana", skills="{python}")
        leads = {
            status: self.opportunity(self.me, title="python work")
            for status in ("dismissed", "pitched", "converted")
        }

        def decided_meanwhile(*_, **__):
            for status, lead in leads.items():
                self.db.execute("update opportunity set status = %s where id = %s", [status, lead])
            return SimpleNamespace(structured_output=BatchFitScores(scores=[
                PostingScore(posting=n, score=90, rationale="fine") for n in (1, 2, 3)
            ]))

        with patch("clockwork.tools.sourcing.invoke_model", decided_meanwhile), as_user(self.me):
            score_in_batches(choose_unscored(5)[0])
        for status, lead in leads.items():
            row = self.row("opportunity", id=lead)
            self.assertEqual(row["status"], status)
            self.assertIsNotNone(row["fit_score"])


class ToolTest(ReadTest):
    def test_recall_and_get_thread_stay_in_the_workspace(self):
        self.insert("profile", user_id=self.me, name="Dana")
        thread, won = self.conversation(self.me, stage="won", intent="i", estimated_value=5)
        self.conversation(self.me, stage="new")
        self.conversation(self.other, stage="won")
        self.insert("message", thread_id=thread, user_id=self.me, direction="inbound", body="hi")
        with as_user(self.me):
            context = recall("x")
            found = get_thread(thread)
        self.assertEqual(context["profile"]["name"], "Dana")
        self.assertEqual(
            context["past_deals"],
            [{"id": won, "intent": "i", "stage": "won", "estimated_value": 5}],
        )
        self.assertEqual((found["thread"]["id"], len(found["messages"])), (thread, 1))
        with as_user(self.other):
            hidden = get_thread(thread)
        self.assertEqual(hidden, {"thread": None, "messages": []})

    def test_qualifying_a_lead_writes_the_score_and_keeps_a_later_stage(self):
        _, new = self.conversation(self.me)
        _, quoted = self.conversation(
            self.me, stage="quoted", intent="already said", estimated_value=1200)
        score = LeadScore(score="hot", rationale="r", estimated_value=900, intent="guessed")
        with patch("clockwork.tools.batch_a.invoke_model",
                   return_value=SimpleNamespace(structured_output=score)), as_user(self.me):
            qualify_lead(new)
            qualify_lead(quoted)
        first, second = self.row("deal", id=new), self.row("deal", id=quoted)
        self.assertEqual((first["stage"], first["intent"], first["score"]),
                         ("qualified", "guessed", "hot"))
        self.assertEqual((second["stage"], second["intent"]), ("quoted", "already said"))
        self.assertEqual(first["estimated_value"], 900)
        # A quote's total is what the work is worth, not the model's guess.
        self.assertEqual(second["estimated_value"], 1200)
        with as_user(self.other), self.assertRaises(NotFound):
            qualify_lead(new)

    def test_an_overdue_invoice_gets_a_reminder_to_approve(self):
        thread, deal = self.conversation(self.me, intent="site")
        invoice = self.invoice(self.me, deal, status="sent", due_at=ago(days=3), chase_count=1)
        with patch("clockwork.tools.money.invoke_model", return_value="Please pay"), \
                as_user(self.me):
            result = chase_payment_for(invoice)
        self.assertEqual((result["action"], result["days_overdue"]), ("chase_drafted", 3))
        card = self.row("approval", id=result["approval_id"])
        self.assertEqual(card["payload"]["thread_id"], thread)
        self.assertEqual(card["user_id"].hex, self.me.replace("-", ""))
        with patch("clockwork.tools.money.invoke_model", return_value="Please pay"), \
                as_user(self.me):
            again = chase_payment_for(invoice)
        self.assertEqual(again["action"], "none")
        self.assertEqual(len(self.rows("approval", action_type="send_payment_chase", user_id=self.me)), 1)
        with as_user(self.other), self.assertRaises(NotFound):
            chase_payment_for(invoice)


class RunRecordTest(ReadTest):
    def setUp(self):
        super().setUp()
        self.enterContext(db.as_user(self.me))  # as the request that calls these

    def test_a_run_ends_with_its_steps_and_total_cost(self):
        with manual_run(self.me, label="label", trigger_ref="ref") as run:
            with db.connection() as conn:
                cost = record_usage(
                    conn, user_id=self.me, run_id=run.id, role=Role.WRITER,
                    replies=[replace(says(""), input_tokens=i, output_tokens=o)
                             for i, o in ((1_000_000, 0), (0, 500_000))],
                )
            run.step("did it", tool="t", payload={"a": 1})
        self.assertEqual(cost, 2.0)
        row = self.row("agent_run", id=run.id)
        self.assertEqual(
            (row["status"], row["outcome"], float(row["total_cost_usd"]), row["trigger_ref"]),
            ("completed", "label", 2.0, "ref"),
        )
        self.assertIsNotNone(row["completed_at"])
        step = self.row("agent_event", run_id=run.id)
        self.assertEqual((step["seq"], step["kind"], step["payload"]), (1, "decision", {"a": 1}))
        self.assertEqual(len(self.rows("token_ledger", run_id=run.id)), 2)
        self.assertEqual(spent_today_usd(self.me), 2.0)

    def test_a_question_to_a_model_is_paid_for_even_when_the_answer_is_no_use(self):
        model = ScriptedModel(says("no idea"), says("still none"))
        with patch("clockwork.ledger.get_model", return_value=model), \
                manual_run(self.me, label="label") as run:
            with self.assertRaises(StructuredOutputError):
                invoke_model(Role.EXTRACTOR, "score it", structured_output_model=LeadScore)
        self.assertEqual(len(self.rows("token_ledger", run_id=run.id)), 2)
        [step] = self.rows("agent_event", run_id=run.id)
        self.assertEqual((step["kind"], step["tool_name"], step["input_tokens"], step["rationale"]),
                         ("model_call", "LeadScore", 20, "extractor model · groq/fake"))

    def test_a_failed_run_says_why(self):
        with self.assertRaises(RuntimeError):
            with manual_run(self.me, label="label") as run:
                raise RuntimeError("boom")
        row = self.row("agent_run", id=run.id)
        self.assertEqual((row["status"], row["outcome"]), ("failed", "label"))
        self.assertIn("boom", row["error"])
        self.assertEqual(self.row("agent_event", run_id=run.id)["kind"], "error")

    def test_the_spend_cap_degrades_the_orchestrator(self):
        self.assertEqual(resolve_role(self.me, Role.ORCHESTRATOR), Role.ORCHESTRATOR)
        self.app_setting(self.me, daily_spend_cap_usd=0)
        self.assertEqual(resolve_role(self.me, Role.ORCHESTRATOR), Role.WRITER)
