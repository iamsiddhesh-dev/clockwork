"""A yes is held for a few seconds and can be taken back, and so can a no.

The hold ends in a job, so an undo may meet it at any moment. Whichever comes
first wins, and the other finds out: nothing is ever half undone.
"""

import threading
import time
import uuid
from unittest.mock import patch

from clockwork import decisions, worker
from clockwork.db import as_user, connection
from clockwork.repo import approvals, jobs
from clockwork.tools.approvals import Refused
from tests.integration.base import DatabaseTest
from tests.integration.test_requested import PASSING


class HoldTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.thread, self.deal = self.conversation(self.me)

    def quote_card(self) -> tuple[str, str]:
        quote = self.quote(self.me, self.deal)
        card = self.approval(
            self.me, "send_quote", quote_id=quote, deal_id=self.deal, thread_id=self.thread,
            body="Q", total=1200.5,
        )
        return quote, card

    def reply_card(self) -> str:
        return self.approval(self.me, "send_email", thread_id=self.thread, body="Hello")

    def approve(self, card: str) -> dict:
        res = self.post(f"/approvals/{card}/approve")
        self.assertEqual(res.status_code, 202, res.text)
        return res.json()

    def undo(self, card: str):
        return self.post(f"/approvals/{card}/undo")

    def lease(self) -> dict:
        """A worker has the job, and has not begun."""
        self.db.execute(
            "update job set run_after = now() where user_id = %s and status = 'queued'", [self.me]
        )
        with as_user(self.me), connection() as conn:
            [job] = jobs.lease(
                conn, kinds=["carry_out"], worker="w", lease_seconds=30, user_id=self.me
            )
        return job

    def assert_untouched(self, card: str, quote: str | None = None) -> None:
        after = self.row("approval", id=card)
        self.assertEqual(
            (after["status"], after["decided_at"], after["held_until"], after["held_job"]),
            ("pending", None, None, None),
        )
        for table in ("message", "outbox", "task"):
            self.assertEqual(self.rows(table, user_id=self.me), [], table)
        if quote:
            self.assertEqual(self.row("quote", id=quote)["status"], "draft")
            self.assertEqual(self.row("deal", id=self.deal)["stage"], "new")


class YesTest(HoldTest):
    def test_nothing_happens_until_the_hold_is_over(self):
        quote, card = self.quote_card()
        answer = self.approve(card)
        self.assertEqual((answer["status"], answer["held_for"]), ("held", decisions.HOLD_SECONDS))
        self.assertEqual(self.drain(), [], "not runnable yet")
        self.assertEqual(self.row("quote", id=quote)["status"], "draft")
        self.assertEqual(self.rows("message", user_id=self.me), [])

        [shown] = self.call("GET", "/approvals?status=sending").json()
        self.assertTrue(0 < shown["held_for"] <= decisions.HOLD_SECONDS)
        self.assertEqual(self.call("GET", "/approvals").json(), [])

        self.end_hold(card)
        self.assertEqual(self.row("quote", id=quote)["status"], "sent")
        self.drain()
        self.assertEqual(self.row("approval", id=card)["status"], "executed")
        self.assertEqual(self.row("agent_run", id=answer["run_id"])["status"], "completed")

    def test_the_hold_runs_out_by_itself(self):
        """No request ends it: the tab may be long closed."""
        card = self.reply_card()
        with patch.object(decisions, "HOLD_SECONDS", 0.5):
            started = time.monotonic()
            self.approve(card)
        ran = []
        while not ran and time.monotonic() - started < 15:
            time.sleep(0.05)
            ran = self.drain()
        self.assertGreaterEqual(time.monotonic() - started, 0.5, "it went before the hold was over")
        self.assertEqual([r["job_kind"] for r in ran], ["carry_out", "deliver_letter"])
        self.assertEqual(self.row("approval", id=card)["status"], "executed")

    def test_undo_puts_everything_back(self):
        quote, card = self.quote_card()
        run = self.approve(card)["run_id"]
        res = self.undo(card)
        self.assertEqual((res.status_code, res.json()), (200, {"status": "pending"}))
        self.assert_untouched(card, quote)
        self.assertEqual(self.rows("job", user_id=self.me), [])
        ended = self.row("agent_run", id=run)
        self.assertEqual(ended["status"], "completed")
        self.assertIn("took it back", ended["outcome"])
        self.assertEqual(self.undo(card).status_code, 200, "asked twice")

    def test_undo_after_it_went_is_too_late(self):
        card = self.reply_card()
        self.approve(card)
        self.end_hold(card)
        for _ in range(2):  # being delivered, then delivered
            res = self.undo(card)
            self.assertEqual(res.status_code, 409)
            self.assertIn("already gone out", res.json()["detail"])
            self.drain()
        self.assertEqual(self.row("approval", id=card)["status"], "executed")

    def test_a_job_from_a_yes_taken_back_cannot_cut_the_next_hold_short(self):
        card = self.reply_card()
        self.approve(card)
        job = self.lease()
        self.undo(card)
        self.approve(card)
        worker.run_one(job)
        self.assertEqual(self.row("approval", id=card)["status"], "held")
        self.assertEqual(self.rows("message", user_id=self.me), [])
        self.end_hold(card)
        self.assertEqual(len(self.rows("message", thread_id=self.thread)), 1)

    def test_undo_and_the_job_at_once_agree(self):
        won = {"undo": 0, "job": 0}
        # Who loses sets off sooner the next time, so on a fast machine or a
        # slow one the two keep meeting.
        head_start = 0.0
        for _ in range(30):
            card = self.reply_card()
            self.approve(card)
            job = self.lease()
            undo_waits, job_waits = max(0, -head_start), max(0, head_start)

            def undo(c=card, wait=undo_waits):
                time.sleep(wait)
                return self.undo(c).status_code

            def carry_out(j=job, wait=job_waits):
                time.sleep(wait)
                return worker.run_one(j)

            undone, _ = self.at_once(undo, carry_out)

            sent = len(self.rows("outbox", approval_id=card))
            status = self.row("approval", id=card)["status"]
            self.assertEqual(
                (undone, status, sent), (200, "pending", 0) if undone == 200 else (409, "approved", 1)
            )
            won["undo" if undone == 200 else "job"] += 1
            head_start += -0.006 if undone == 200 else 0.006
        self.assertTrue(all(won.values()), f"both sides must have won some: {won}")

    def test_undo_waits_for_a_job_that_has_begun(self):
        """The job holds its transaction open. The undo must not answer from
        what it saw before."""
        _, card = self.quote_card()
        self.approve(card)
        job = self.lease()
        inside, release = threading.Event(), threading.Event()
        real = approvals.mark_approved

        def slow(*a, **kw):
            inside.set()
            release.wait(10)
            return real(*a, **kw)

        answers = {}
        with patch("clockwork.repo.approvals.mark_approved", slow):
            carrying = threading.Thread(target=worker.run_one, args=(job,))
            carrying.start()
            self.assertTrue(inside.wait(10))
            undoing = threading.Thread(target=lambda: answers.update(undo=self.undo(card)))
            undoing.start()
            time.sleep(0.4)
            self.assertNotIn("undo", answers)
            release.set()
            carrying.join(10)
            undoing.join(10)
        self.assertEqual(answers["undo"].status_code, 409)
        self.assertEqual(self.row("approval", id=card)["status"], "approved")

    def test_undo_and_a_job_giving_up_at_once_do_not_deadlock(self):
        """One closes the job and then the card, the other needs both."""
        for _ in range(15):
            card = self.reply_card()
            self.approve(card)
            job = self.lease()
            with patch("clockwork.decisions.execute_approval", side_effect=ValueError("no")):
                undone, report = self.at_once(
                    lambda c=card: self.undo(c).status_code, lambda j=job: worker.run_one(j)
                )
            self.assertEqual(undone, 200)
            self.assertIn(report["status"], ("dead", "lost"))
            self.assertEqual(self.row("approval", id=card)["status"], "pending")
            self.assertEqual(self.rows("job", user_id=self.me), [])

    def test_a_passing_failure_can_still_be_taken_back(self):
        card = self.reply_card()
        self.approve(card)
        with patch("clockwork.decisions.execute_approval", side_effect=PASSING):
            report = self.end_hold(card)
        self.assertEqual(report["status"], "queued")
        self.assertEqual(self.row("approval", id=card)["status"], "held")
        self.assertEqual(self.undo(card).status_code, 200)
        self.assert_untouched(card)

    def test_what_changed_during_the_hold_is_said_on_the_card(self):
        card = self.reply_card()
        run = self.approve(card)["run_id"]
        with patch("clockwork.letters.checked_route", side_effect=Refused("They opted out.")):
            self.end_hold(card)
        after = self.row("approval", id=card)
        self.assertEqual((after["status"], after["last_error"]), ("pending", "They opted out."))
        self.assertEqual(self.row("agent_run", id=run)["status"], "failed")
        self.assertEqual(self.rows("job", user_id=self.me), [])

    def test_a_worker_that_died_after_carrying_it_out_does_not_do_it_twice(self):
        card = self.reply_card()
        run = self.approve(card)["run_id"]
        with patch("clockwork.repo.jobs.succeed", side_effect=PASSING):
            with self.assertRaises(type(PASSING)):
                self.end_hold(card)
        self.db.execute(
            "update job set lease_until = now() - interval '1 second' "
            "where user_id = %s and status = 'leased'", [self.me]
        )
        self.drain()
        self.assertEqual(len(self.rows("message", thread_id=self.thread)), 1)
        self.assertEqual(self.row("approval", id=card)["status"], "executed")
        self.assertEqual(self.row("agent_run", id=run)["status"], "completed")

    def test_paid_during_the_hold_sends_no_reminder(self):
        invoice = self.invoice(self.me, self.deal, status="sent", chase_count=1)
        card = self.approval(
            self.me, "send_payment_chase", invoice_id=invoice, thread_id=self.thread, body="C"
        )
        run = self.approve(card)["run_id"]
        self.assertEqual(self.post(f"/invoices/{invoice}/paid").status_code, 200)
        self.end_hold(card)
        self.assertEqual(self.row("approval", id=card)["status"], "rejected")
        self.assertEqual(self.rows("message", user_id=self.me), [])
        self.assertIn("Not sent", self.row("agent_run", id=run)["outcome"])
        res = self.undo(card)
        self.assertEqual((res.status_code, "is paid" in res.json()["detail"]), (409, True))

    def test_a_held_card_cannot_be_edited_or_decided_again(self):
        card = self.reply_card()
        self.approve(card)
        self.assertEqual(self.post(f"/approvals/{card}/approve").status_code, 409)
        self.assertEqual(self.post(f"/approvals/{card}/reject").status_code, 409)
        edit = self.call("PATCH", f"/approvals/{card}", json={"payload": {"body": "x"}})
        self.assertEqual(edit.status_code, 409)


class NoTest(HoldTest):
    def reject(self, card: str) -> None:
        self.assertEqual(self.post(f"/approvals/{card}/reject").status_code, 200)

    def assert_replaced(self, card: str) -> None:
        self.assertEqual(self.undo(card).status_code, 409)
        self.assertEqual(self.row("approval", id=card)["status"], "rejected")

    def test_a_no_to_a_quote_comes_back_with_its_draft(self):
        quote, card = self.quote_card()
        self.reject(card)
        self.assertEqual(self.row("quote", id=quote)["status"], "void")
        self.assertEqual(self.undo(card).json(), {"status": "pending"})
        self.assert_untouched(card, quote)
        self.say_yes(card)
        self.assertEqual(self.row("quote", id=quote)["status"], "sent")

    def test_not_once_the_deal_was_quoted_again(self):
        quote, card = self.quote_card()
        self.reject(card)
        self.quote(self.me, self.deal)
        self.assert_replaced(card)
        self.assertEqual(self.row("quote", id=quote)["status"], "void")

    def test_not_once_another_letter_was_drafted(self):
        invoice = self.invoice(self.me, self.deal, status="sent")
        posting = self.insert("opportunity", user_id=self.me, external_id="x1", title="T")
        for action, about in (
            ("send_email", {"thread_id": self.thread}),
            ("send_payment_chase", {"invoice_id": invoice, "thread_id": self.thread}),
            ("send_pitch", {"opportunity_id": posting}),
        ):
            with self.subTest(action=action):
                card = self.approval(self.me, action, body="Hi", **about)
                self.reject(card)
                self.assertEqual(self.undo(card).status_code, 200)
                self.reject(card)
                self.approval(self.me, action, body="Hi again", **about)
                self.assert_replaced(card)

    def pitched(self, **lead) -> tuple[str, str]:
        lead = self.insert(
            "opportunity", user_id=self.me, external_id=str(uuid.uuid4()), title="T",
            **({"status": "pitched", "fit_score": 80} | lead),
        )
        return lead, self.approval(self.me, "send_pitch", opportunity_id=lead, body="Hi")

    def status_of(self, lead: str) -> str:
        return self.row("opportunity", id=lead)["status"]

    def test_a_no_to_a_pitch_leaves_the_lead_open_to_another(self):
        for score, before in ((80, "scored"), (None, "new")):
            with self.subTest(score=score):
                lead, card = self.pitched(fit_score=score)
                self.reject(card)
                self.assertEqual(self.status_of(lead), before)
                self.assertEqual(self.undo(card).json(), {"status": "pending"})
                self.assertEqual(self.status_of(lead), "pitched")

    def test_a_lead_put_aside_stays_there(self):
        lead, card = self.pitched(status="dismissed")
        self.reject(card)
        self.assertEqual(self.status_of(lead), "dismissed")
        self.assertEqual(self.undo(card).status_code, 200)
        self.assertEqual(self.status_of(lead), "dismissed")

    def test_a_no_to_an_invoice_comes_back_unless_it_was_raised_again(self):
        quote = self.quote(self.me, self.deal, status="accepted")
        invoice = self.invoice(self.me, self.deal, quote_id=quote)
        card = self.approval(self.me, "send_invoice", invoice_id=invoice, thread_id=self.thread)
        self.reject(card)
        self.assertEqual(self.undo(card).status_code, 200)
        self.assertEqual(self.row("invoice", id=invoice)["status"], "draft")
        self.reject(card)
        self.invoice(self.me, self.deal, quote_id=quote, number="INV-0002")
        self.assert_replaced(card)
        self.assertEqual(self.row("invoice", id=invoice)["status"], "void")
