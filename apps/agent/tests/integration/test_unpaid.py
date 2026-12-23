""""Mark as paid" can be taken back.

Marking an invoice paid stops everything that would chase it. Undoing that puts
back exactly what it stopped, and nothing else: a reminder waits for a yes
again (never sends on the strength of an earlier one), and the next payment
check is due when it was. Reminders are written by jobs while all this goes on,
so the second half is about those meeting a paid mark or its undo part way.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from clockwork import scheduler
from clockwork.db import as_user
from clockwork.repo import deals
from clockwork.runs import manual_run
from clockwork.tools import money
from tests.integration.test_reads import ago
from tests.integration.test_requested import MODEL, SEND, RequestedTest

WAITING = ("pending", "held", "approved")


class UnpaidTest(RequestedTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam")
        self.thread, self.deal = self.conversation(self.me, intent="site", stage="quoted")
        self.invoice_id = self.invoice(
            self.me, self.deal, status="sent", due_at=ago(days=3), chase_count=1
        )

    # ── what is there ───────────────────────────────────────────────────

    def check(self, due_at: str = "2099-01-01T00:00:00Z", status: str = "pending") -> str:
        return self.insert(
            "task", user_id=self.me, kind="invoice_chase", subject_type="invoice",
            subject_id=self.invoice_id, due_at=due_at, status=status, payload={"reason": "r"},
            idempotency_key=f"invoice_chase:invoice:{self.invoice_id}",
        )

    def reminder(self, **values) -> str:
        card = self.approval(
            self.me, "send_payment_chase", invoice_id=self.invoice_id, thread_id=self.thread,
            body="C",
        )
        if values:
            sets = ", ".join(f"{k} = %s" for k in values)
            self.db.execute(f"update approval set {sets} where id = %s", [*values.values(), card])
        return card

    def reminders(self) -> list[dict]:
        return self.rows("approval", user_id=self.me, action_type="send_payment_chase")

    def live(self) -> list[dict]:
        return [c for c in self.reminders() if c["status"] in WAITING]

    def now_invoice(self) -> dict:
        return self.row("invoice", id=self.invoice_id)

    # ── what is done ────────────────────────────────────────────────────

    def paid(self) -> str:
        res = self.post(f"/invoices/{self.invoice_id}/paid")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["paid_at"]

    def undo(self, paid_at: str, **kw):
        return self.post(f"/invoices/{self.invoice_id}/paid/undo", json={"paid_at": paid_at}, **kw)

    def undone(self, paid_at: str) -> None:
        res = self.undo(paid_at)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["status"], "sent")

    def draft(self) -> dict:
        """What "Chase now" and a payment check both do."""
        with as_user(self.me), \
                manual_run(self.me, label="Chase a payment", trigger_ref=self.invoice_id):
            return money.chase_payment_for(self.invoice_id)

    def fire_checks(self) -> None:
        self.db.execute("select promote_due_tasks(%s)", [self.me])


class UndoPaidTest(UnpaidTest):
    def test_everything_the_mark_changed_is_put_back(self):
        task, card = self.check(), self.reminder()
        due = self.row("task", id=task)["due_at"]
        self.undone(self.paid())

        invoice = self.now_invoice()
        self.assertEqual((invoice["status"], invoice["paid_at"]), ("sent", None))
        self.assertEqual(self.row("deal", id=self.deal)["stage"], "quoted")
        after = self.row("task", id=task)
        self.assertEqual((after["status"], after["due_at"]), ("pending", due))
        back = self.row("approval", id=card)
        self.assertEqual((back["status"], back["decided_at"]), ("pending", None))

    def test_a_held_reminder_comes_back_waiting_and_is_not_sent(self):
        card = self.reminder()
        run = self.post(f"/approvals/{card}/approve").json()["run_id"]
        self.undone(self.paid())

        back = self.row("approval", id=card)
        self.assertEqual(
            (back["status"], back["held_job"], back["held_until"]), ("pending", None, None)
        )
        self.assertIsNone(self.end_hold(card), "the old yes must not carry it out")
        self.drain()
        self.assertEqual(self.rows("message", user_id=self.me), [])
        done = self.run_of(run)
        self.assertEqual(done["status"], "completed")
        self.assertIn("Not sent", done["outcome"])

    def test_a_reminder_the_person_turned_down_stays_down(self):
        card = self.reminder()
        self.assertEqual(self.post(f"/approvals/{card}/reject").status_code, 200)
        self.undone(self.paid())
        self.assertEqual(self.row("approval", id=card)["status"], "rejected")

    def test_a_check_already_done_or_never_set_stays_so(self):
        task = self.check(status="done")
        self.undone(self.paid())
        self.assertEqual(self.row("task", id=task)["status"], "done")

    def test_a_deal_moved_on_since_is_left_where_it_is(self):
        paid_at = self.paid()
        self.db.execute("update deal set stage = 'lost' where id = %s", [self.deal])
        self.undone(paid_at)
        self.assertEqual(self.row("deal", id=self.deal)["stage"], "lost")

    def test_asking_twice_answers_the_same(self):
        self.reminder()
        paid_at = self.paid()
        codes = self.at_once(*[lambda: self.undo(paid_at).status_code] * 2)
        self.assertEqual(codes, [200, 200])
        self.undone(paid_at)
        self.assertEqual(len(self.live()), 1)

    def test_marking_paid_twice_keeps_what_to_put_back(self):
        task = self.check()
        paid_at = self.paid()
        self.assertEqual(self.paid(), paid_at)
        self.undone(paid_at)
        self.assertEqual(self.row("task", id=task)["status"], "pending")
        self.assertEqual(self.row("deal", id=self.deal)["stage"], "quoted")

    def test_an_old_undo_does_not_undo_a_later_payment(self):
        first = self.paid()
        self.undone(first)
        self.paid()
        self.assertEqual(self.undo(first).status_code, 409)
        self.assertEqual(self.now_invoice()["status"], "paid")

    def test_only_the_owner_can_undo(self):
        paid_at = self.paid()
        self.assertEqual(self.undo(paid_at, user=self.other).status_code, 404)
        self.assertEqual(self.now_invoice()["status"], "paid")


class UndoMeetsAReminderTest(UnpaidTest):
    def test_a_check_that_ran_while_it_was_paid_is_armed_again(self):
        task = self.check(due_at=ago(days=1))
        self.fire_checks()
        paid_at = self.paid()
        self.drain()  # finds it paid, and finishes the task
        self.assertEqual(self.row("task", id=task)["status"], "done")

        self.undone(paid_at)
        self.assertEqual(self.row("task", id=task)["status"], "pending")
        self.fire_checks()
        with patch(MODEL, return_value="Please pay."):
            self.drain()
        self.assertEqual(len(self.live()), 1)

    def test_a_check_still_queued_when_undone_drafts_one_reminder(self):
        self.check(due_at=ago(days=1))
        self.fire_checks()
        self.undone(self.paid())
        self.fire_checks()  # must not queue a second
        with patch(MODEL, return_value="Please pay."):
            self.drain()
        self.assertEqual(len(self.live()), 1)

    def test_undone_while_a_check_is_mid_run_it_still_happens(self):
        """The job has read the invoice as paid, and has not yet finished."""
        task = self.check(due_at=ago(days=1))
        self.fire_checks()
        paid_at = self.paid()
        real = scheduler.chase_payment_for

        def then_undone(invoice_id):
            found = real(invoice_id)
            with ThreadPoolExecutor(1) as other:
                other.submit(self.undone, paid_at).result()
            return found

        with patch.object(scheduler, "chase_payment_for", then_undone):
            self.drain()
        self.assertEqual(self.row("task", id=task)["status"], "pending")

    def test_paid_while_a_reminder_is_being_written_saves_none(self):
        def pays_meanwhile(*_, **__):
            with ThreadPoolExecutor(1) as other:
                other.submit(self.paid).result()
            return "Please pay."

        with patch(MODEL, side_effect=pays_meanwhile):
            result = self.draft()
        self.assertEqual(result["action"], "none")
        self.assertEqual(self.reminders(), [])

    def test_paid_and_undone_while_a_reminder_is_being_written_leaves_one(self):
        card = self.reminder(status="rejected")

        def meanwhile(*_, **__):
            with ThreadPoolExecutor(1) as other:
                other.submit(lambda: self.undone(self.paid())).result()
            return "Please pay."

        with patch(MODEL, side_effect=meanwhile):
            self.draft()
        self.assertEqual(len(self.live()), 1)
        self.assertEqual(self.row("approval", id=card)["status"], "rejected")

    def test_a_newer_reminder_is_kept_and_the_old_one_stays_down(self):
        old = self.reminder()
        paid_at = self.paid()
        newer = self.reminder()
        self.undone(paid_at)
        self.assertEqual([str(c["id"]) for c in self.live()], [newer])
        self.assertEqual(self.row("approval", id=old)["status"], "rejected")

    def test_paid_as_a_reminder_is_being_saved_takes_it_too(self):
        """The mark looks for reminders, then waits for the invoice, which the
        draft holds until it has saved one."""
        saving = threading.Event()
        real = money.create_approval

        def slow(*a, **kw):
            saved = real(*a, **kw)
            saving.set()
            time.sleep(0.3)
            return saved

        with patch.object(money, "create_approval", slow), \
                patch(MODEL, return_value="Please pay."), ThreadPoolExecutor(2) as pool:
            drafting = pool.submit(self.draft)
            self.assertTrue(saving.wait(10))
            paying = pool.submit(self.paid)
            drafting.result()
            paid_at = paying.result()
        self.assertEqual(self.live(), [])
        self.undone(paid_at)
        self.assertEqual(len(self.live()), 1, "and the undo brings it back")

    def test_undo_and_a_draft_at_the_same_moment(self):
        for _ in range(10):
            self.db.execute("delete from approval where user_id = %s", [self.me])
            self.reminder()
            paid_at = self.paid()
            with patch(MODEL, return_value="Please pay."):
                self.at_once(lambda: self.undone(paid_at), self.draft)
            self.assertEqual(len(self.live()), 1)

    def test_undo_and_paid_at_the_same_moment(self):
        task = self.check()
        for _ in range(10):
            self.db.execute("delete from approval where user_id = %s", [self.me])
            card = self.reminder()
            first = self.paid()
            self.at_once(lambda: self.undo(first), self.paid)
            status = self.now_invoice()["status"]
            seen = (
                status,
                self.row("task", id=task)["status"],
                self.row("approval", id=card)["status"],
            )
            self.assertIn(seen, [("paid", "cancelled", "rejected"), ("sent", "pending", "pending")])
            if status == "paid":
                self.undone(self.paid())


class UndoMeetsAnApprovedReminderTest(UnpaidTest):
    """Approved, carried out, and not yet delivered."""

    def approved(self) -> tuple[str, str]:
        card = self.reminder()
        return card, self.say_yes(card).json()["run_id"]

    def test_undone_before_delivery_it_still_goes(self):
        card, run = self.approved()
        self.undone(self.paid())
        with patch(SEND, return_value="stub") as send:
            self.drain()
        self.assertEqual(send.call_count, 1)
        self.assertEqual(self.row("approval", id=card)["status"], "executed")

    def test_withdrawn_before_the_undo_it_stays_withdrawn_and_the_check_returns(self):
        card, run = self.approved()
        paid_at = self.paid()
        with patch(SEND, side_effect=AssertionError("chased a client who paid")):
            self.drain()
        self.undone(paid_at)
        self.assertEqual(self.row("approval", id=card)["status"], "rejected")
        self.assertEqual(
            [t["status"] for t in self.rows("task", subject_id=self.invoice_id)], ["pending"]
        )
        self.assertEqual(self.now_invoice()["chase_count"], 1)

    def test_delivery_waits_for_an_undo_under_way(self):
        card, run = self.approved()
        paid_at = self.paid()
        undoing = threading.Event()
        real = deals.set_stage

        def slow(*a, **kw):
            real(*a, **kw)
            undoing.set()
            time.sleep(0.5)

        with patch.object(deals, "set_stage", slow), patch(SEND, return_value="stub") as send, \
                ThreadPoolExecutor(2) as pool:
            taking_back = pool.submit(self.undone, paid_at)
            self.assertTrue(undoing.wait(10))
            self.drain()
            taking_back.result()
        self.assertEqual(send.call_count, 1, "read the invoice before the undo was done")
        self.assertEqual(self.row("approval", id=card)["status"], "executed")
