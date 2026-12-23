"""What a click queues: delivering an approved letter, and "Chase now".

The route answers 202 with a run; the worker carries it on. These follow it
to the end, through failures, retries and workers that die.
"""

import time
from pathlib import Path
from unittest.mock import patch

from psycopg import OperationalError
from psycopg.errors import UniqueViolation

from clockwork import worker
from clockwork.db import as_user, transaction
from clockwork.repo import approvals, jobs
from tests.integration.test_reads import ReadTest, ago

PASSING = OperationalError("connection lost")
MODEL = "clockwork.tools.money.invoke_model"
SEND = "clockwork.delivery.send"


class RequestedTest(ReadTest):
    def hurry(self) -> None:
        """Skip the backoff a failed attempt waits out."""
        self.db.execute(
            "update job set run_after = now() where user_id = %s and status = 'queued'", [self.me]
        )

    def worker_dies(self) -> None:
        """Take the next job and never come back."""
        job = worker._lease_next(list(worker.KINDS), "dies", self.me, None)
        self.assertIsNotNone(job)
        self.db.execute(
            "update job set lease_until = now() - interval '1 second' where id = %s", [job["id"]]
        )

    def run_of(self, run_id: str) -> dict:
        return self.row("agent_run", id=run_id)

    def steps(self, run_id: str) -> list[dict]:
        return self.db.execute(
            "select * from agent_event where run_id = %s order by seq", [run_id]
        ).fetchall()


class DeliveryTest(RequestedTest):
    def approved(self) -> tuple[str, str, str]:
        thread, _ = self.conversation(self.me)
        card = self.approval(self.me, "send_email", thread_id=thread, body="Hello")
        run = self.say_yes(card).json()["run_id"]
        return thread, card, run

    def statuses(self, card: str, run: str) -> tuple[str, str, str]:
        return (
            self.row("outbox", approval_id=card)["status"],
            self.row("approval", id=card)["status"],
            self.run_of(run)["status"],
        )

    def test_the_letter_is_written_with_the_approval_and_sent_by_the_worker(self):
        thread, card, run = self.approved()
        self.assertEqual(self.statuses(card, run), ("pending", "approved", "running"))
        with patch(SEND, return_value="stub") as send:
            self.drain()
        self.assertEqual(self.statuses(card, run), ("sent", "executed", "completed"))
        letter = send.call_args.args[0]
        self.assertEqual((letter["body"], str(letter["thread_id"])), ("Hello", thread))
        self.assertEqual([s["seq"] for s in self.steps(run)], [1, 1000])
        self.assertEqual(
            {j["kind"]: j["status"] for j in self.rows("job", user_id=self.me)},
            {"carry_out": "succeeded", "deliver_letter": "succeeded"},
        )

    def test_a_passing_failure_is_tried_again_on_the_same_run(self):
        _, card, run = self.approved()
        with patch(SEND, side_effect=PASSING):
            [report] = self.drain()
        self.assertEqual(report["status"], "queued")
        self.assertEqual(self.statuses(card, run), ("pending", "approved", "running"))
        self.assertIn("trying again in", self.steps(run)[-1]["rationale"])
        self.hurry()
        self.drain()
        self.assertEqual(self.statuses(card, run), ("sent", "executed", "completed"))
        self.assertIsNone(self.run_of(run)["error"])

    def test_giving_up_says_so_everywhere_and_a_retry_recovers(self):
        thread, card, run = self.approved()
        with patch(SEND, side_effect=ValueError("no such address")):
            [report] = self.drain()
        self.assertEqual(report["status"], "dead")
        self.assertEqual(self.statuses(card, run), ("failed", "failed", "failed"))
        self.assertIn("no such address", self.row("outbox", approval_id=card)["last_error"])

        self.assertEqual(self.post(f"/jobs/{report['job_id']}/retry").status_code, 200)
        self.assertEqual(self.run_of(run)["status"], "running")
        self.drain()
        self.assertEqual(self.statuses(card, run), ("sent", "executed", "completed"))
        self.assertEqual(len(self.rows("message", thread_id=thread)), 1)

    def test_a_worker_that_dies_leaves_the_run_open_for_the_next(self):
        _, card, run = self.approved()
        self.worker_dies()
        with as_user(self.me), transaction() as conn:
            self.assertEqual(len(worker._reap(conn)), 1)
        # Still running: a screen following it would take "failed" as the end.
        self.assertEqual(self.statuses(card, run), ("pending", "approved", "running"))
        [report] = self.drain()
        self.assertEqual((report["status"], report["attempt"]), ("succeeded", 2))
        self.assertEqual(self.statuses(card, run), ("sent", "executed", "completed"))

    def test_a_worker_that_dies_on_the_last_attempt_fails_the_approval_too(self):
        _, card, run = self.approved()
        self.db.execute("update job set attempts = max_attempts - 1 where user_id = %s", [self.me])
        self.worker_dies()
        self.assertEqual(self.drain(), [])
        self.assertEqual(self.statuses(card, run), ("failed", "failed", "failed"))
        self.assertIn("lease ran out", self.run_of(run)["error"])

    def test_a_worker_that_dies_after_sending_does_not_send_twice(self):
        """Killed between recording the letter as sent and closing the job."""
        _, card, run = self.approved()
        with patch("clockwork.repo.jobs.succeed", side_effect=PASSING), \
                patch(SEND, return_value="stub") as send:
            with self.assertRaises(OperationalError):
                self.drain()
            self.assertEqual(send.call_count, 1)
        self.db.execute(
            "update job set lease_until = now() - interval '1 second' "
            "where user_id = %s and status = 'leased'", [self.me]
        )
        with patch(SEND, side_effect=AssertionError("sent a second time")):
            self.drain()
        self.assertEqual(self.statuses(card, run), ("sent", "executed", "completed"))

    def test_a_reminder_is_withdrawn_when_the_invoice_is_paid_first(self):
        thread, deal = self.conversation(self.me)
        invoice = self.invoice(self.me, deal, status="sent", chase_count=1)
        card = self.approval(
            self.me, "send_payment_chase", invoice_id=invoice, thread_id=thread, body="C"
        )
        run = self.say_yes(card).json()["run_id"]
        self.assertEqual(self.post(f"/invoices/{invoice}/paid").status_code, 200)

        with patch(SEND, side_effect=AssertionError("chased a client who paid")):
            self.drain()

        self.assertEqual(self.statuses(card, run), ("withdrawn", "rejected", "completed"))
        self.assertIn("Not sent", self.run_of(run)["outcome"])
        self.assertEqual(self.rows("message", thread_id=thread), [])
        self.assertEqual(self.row("invoice", id=invoice)["chase_count"], 1)

    def test_the_database_allows_one_letter_per_approval(self):
        _, card, _ = self.approved()
        with self.assertRaises(UniqueViolation):
            self.insert("outbox", user_id=self.me, approval_id=card)


class ChaseTest(RequestedTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam")
        self.thread, deal = self.conversation(self.me, intent="site")
        self.invoice_id = self.invoice(self.me, deal, status="sent", due_at=ago(days=3))
        self.path = f"/invoices/{self.invoice_id}/chase"

    def reminders(self) -> list[dict]:
        return self.rows("approval", user_id=self.me, action_type="send_payment_chase")

    def test_the_route_answers_before_the_model_is_called(self):
        with patch(MODEL, side_effect=AssertionError("called in the request")):
            res = self.post(self.path)
        self.assertEqual(res.status_code, 202, res.text)
        run = res.json()["run_id"]
        self.assertEqual(self.run_of(run)["status"], "running")

        with patch(MODEL, return_value="Please pay."):
            self.drain()

        done = self.run_of(run)
        self.assertEqual(done["status"], "completed")
        self.assertIn("Drafted a payment reminder (3 days overdue)", done["outcome"])
        [card] = self.reminders()
        self.assertEqual((card["status"], str(card["run_id"])), ("pending", run))

    def test_nothing_to_chase_is_an_outcome(self):
        self.db.execute("update invoice set status = 'paid' where id = %s", [self.invoice_id])
        run = self.post(self.path).json()["run_id"]
        self.drain()
        self.assertIn("Nothing to chase", self.run_of(run)["outcome"])
        self.assertEqual(self.reminders(), [])

    def test_clicks_while_one_is_under_way_follow_the_same_run(self):
        real = jobs.run_in_progress

        def looks_then_dawdles(*a, **kw):
            found = real(*a, **kw)
            time.sleep(0.1)  # long enough for every other click to look too
            return found

        with patch("clockwork.repo.jobs.run_in_progress", looks_then_dawdles):
            runs = {r.json()["run_id"] for r in self.at_once(*[lambda: self.post(self.path)] * 4)}
        self.assertEqual(len(runs), 1)
        self.assertEqual(len(self.rows("job", user_id=self.me)), 1)
        with patch(MODEL, return_value="Please pay."):
            self.drain()
        # once it is over, a click asks again
        self.assertNotIn(self.post(self.path).json()["run_id"], runs)

    def test_a_reminder_drafted_meanwhile_leaves_one(self):
        """A scheduled check saves its reminder while this one's model writes."""
        def slow_model(*_, **__):
            self.approval(
                self.me, "send_payment_chase", invoice_id=self.invoice_id, thread_id=self.thread,
                body="from the scheduled check",
            )
            return "Please pay."

        run = self.post(self.path).json()["run_id"]
        with patch(MODEL, slow_model):
            self.drain()
        self.assertEqual(len(self.reminders()), 1)
        self.assertEqual(self.run_of(run)["status"], "completed")
        self.assertIn("already waiting", self.run_of(run)["outcome"])

    def test_a_failure_for_good_ends_the_run_with_the_reason(self):
        run = self.post(self.path).json()["run_id"]
        with patch(MODEL, side_effect=ValueError("bad prompt")):
            self.drain()
        failed = self.run_of(run)
        self.assertEqual(failed["status"], "failed")
        self.assertIn("bad prompt", failed["error"])

    def test_the_draft_survives_a_worker_that_died_after_saving_it(self):
        run = self.post(self.path).json()["run_id"]
        real = approvals.create

        def saved_then_killed(conn, **kw):
            real(conn, **kw)
            conn.execute("commit")
            raise PASSING

        with patch(MODEL, return_value="Please pay."), \
                patch("clockwork.repo.approvals.create", saved_then_killed):
            self.drain()
        self.hurry()
        with patch(MODEL, side_effect=AssertionError("drafted a second")):
            self.drain()
        self.assertEqual(len(self.reminders()), 1)
        self.assertEqual(self.run_of(run)["status"], "completed")

    def test_someone_elses_invoice_is_not_found(self):
        self.assertEqual(self.post(self.path, user=self.other).status_code, 404)
        self.assertEqual(self.rows("job", user_id=self.other), [])


class LiveReminderMigrationTest(RequestedTest):
    def test_it_keeps_the_newest_of_two_waiting(self):
        """What db/018 does with duplicates that were already there."""
        sql = (Path(__file__).parents[2] / "db" / "018_outbox_and_idempotency.sql").read_text("utf-8")
        start = sql.index("update approval a set status")
        statement = sql[start : sql.index("create unique index approval_one_live_reminder")]
        with self.db.transaction(force_rollback=True):
            self.db.execute("drop index approval_one_live_reminder")
            made = [
                self.insert("approval", user_id=self.me, action_type="send_payment_chase", risk="medium",
                            payload={"invoice_id": "i"}, created_at=ago(days=d))
                for d in (3, 1, 2)
            ]
            self.db.execute(statement)
            self.assertEqual(
                [self.row("approval", id=a)["status"] for a in made],
                ["rejected", "pending", "rejected"],
            )
