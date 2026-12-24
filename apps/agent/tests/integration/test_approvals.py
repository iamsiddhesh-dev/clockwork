"""Approving an action: every write it implies lands, or none does."""

from unittest.mock import patch

from clockwork import worker
from tests.integration.base import DatabaseTest

BROKEN = RuntimeError("the database went away")
NOWHERE = "00000000-0000-4000-8000-000000000000"


class ApproveTest(DatabaseTest):
    def deliver(self) -> None:
        worker.drain(600, user_id=self.me)

    def test_reply_is_recorded_on_the_thread(self):
        thread, _ = self.conversation(self.me)
        approval = self.approval(self.me, "send_email", thread_id=thread, body="Hello")

        res = self.say_yes(approval)

        self.assertEqual(res.status_code, 202, res.text)
        message = self.row("message", thread_id=thread)
        self.assertEqual((message["direction"], message["body"]), ("outbound", "Hello"))
        self.assertIsNotNone(self.row("thread", id=thread)["last_message_at"])
        approved = self.row("approval", id=approval)
        self.assertEqual((approved["status"], approved["executed_at"]), ("approved", None))
        self.assertIsNotNone(approved["decided_at"])

        self.deliver()

        done = self.row("approval", id=approval)
        self.assertEqual((done["status"], done["decided_at"]), ("executed", approved["decided_at"]))
        self.assertIsNotNone(done["executed_at"])

    def test_pitch_opens_a_thread_and_a_deal(self):
        opp = self.insert(
            "opportunity", user_id=self.me, external_id="x1", title="Build it", author="acme"
        )
        approval = self.approval(
            self.me, "send_pitch", opportunity_id=opp, body="Hi", opportunity_title="Build it"
        )

        res = self.say_yes(approval)

        self.assertEqual(res.status_code, 202, res.text)
        deal = self.row("deal", user_id=self.me)
        self.assertEqual((deal["stage"], deal["source"]), ("new", "outbound_pitch"))
        self.assertEqual(self.row("thread", id=deal["thread_id"])["contact_name"], "acme")
        self.assertEqual(self.row("message", thread_id=deal["thread_id"])["body"], "Hi")
        converted = self.row("opportunity", id=opp)
        self.assertEqual((converted["status"], converted["deal_id"]), ("converted", deal["id"]))

    def test_quote_moves_the_deal_and_arms_a_check_in(self):
        thread, deal = self.conversation(self.me)
        quote = self.quote(self.me, deal)
        approval = self.approval(
            self.me, "send_quote", quote_id=quote, deal_id=deal, thread_id=thread, body="Q",
            total=1200.5,
        )

        res = self.say_yes(approval)

        self.assertEqual(res.status_code, 202, res.text)
        self.assertEqual(self.row("quote", id=quote)["status"], "sent")
        moved = self.row("deal", id=deal)
        self.assertEqual((moved["stage"], float(moved["estimated_value"])), ("quoted", 1200.5))
        task = self.row("task", user_id=self.me)
        self.assertEqual((task["kind"], str(task["subject_id"])), ("quote_chase", quote))

    def test_invoice_is_issued_and_its_chase_armed(self):
        thread, deal = self.conversation(self.me)
        invoice = self.invoice(self.me, deal, due_at="2099-01-10T00:00:00Z")
        approval = self.approval(
            self.me, "send_invoice", invoice_id=invoice, deal_id=deal, thread_id=thread, body="I"
        )

        res = self.say_yes(approval)

        self.assertEqual(res.status_code, 202, res.text)
        sent = self.row("invoice", id=invoice)
        self.assertEqual(sent["status"], "sent")
        self.assertIsNotNone(sent["issued_at"])
        task = self.row("task", user_id=self.me)
        self.assertEqual(task["kind"], "invoice_chase")
        self.assertEqual(task["due_at"].date().isoformat(), "2099-01-11")

    def test_chase_counts_up_and_rearms_the_same_task(self):
        thread, deal = self.conversation(self.me)
        invoice = self.invoice(self.me, deal, status="sent", chase_count=1)
        for expected in (2, 3):
            approval = self.approval(
                self.me, "send_payment_chase", invoice_id=invoice, thread_id=thread, body="C"
            )
            res = self.say_yes(approval)
            self.assertEqual(res.status_code, 202, res.text)
            self.assertEqual(self.row("invoice", id=invoice)["chase_count"], expected)
            self.deliver()
        self.assertEqual(self.row("task", user_id=self.me)["status"], "pending")

    def test_chase_for_a_paid_invoice_sends_nothing(self):
        thread, deal = self.conversation(self.me)
        invoice = self.invoice(self.me, deal, status="paid")
        approval = self.approval(
            self.me, "send_payment_chase", invoice_id=invoice, thread_id=thread, body="C"
        )

        res = self.say_yes(approval)

        self.assertEqual(res.status_code, 202, res.text)
        self.assertEqual(self.rows("outbox", user_id=self.me), [])
        run = self.row("agent_run", user_id=self.me)
        self.assertEqual(run["status"], "completed")
        self.assertIn("Nothing was sent", run["outcome"])
        self.assertEqual(self.rows("message", thread_id=thread), [])
        self.assertEqual(self.row("approval", id=approval)["status"], "executed")

    def test_the_decision_is_recorded_as_a_run(self):
        thread, _ = self.conversation(self.me)
        approval = self.approval(self.me, "send_email", thread_id=thread, body="Hello")

        run_id = self.say_yes(approval).json()["run_id"]

        run = self.row("agent_run", user_id=self.me)
        self.assertEqual((str(run["id"]), run["status"], run["trigger_ref"]), (run_id, "running", approval))
        self.deliver()
        run = self.row("agent_run", user_id=self.me)
        self.assertEqual(run["status"], "completed")
        self.assertIn("You approved: Send a reply", run["outcome"])


class ApproveFailureTest(DatabaseTest):
    """A failure part way leaves the world as it was, with the card back in
    the list and saying so."""

    def assert_failed_cleanly(self, approval: str, res) -> None:
        self.assertEqual(res.status_code, 202, res.text)
        self.assertEqual(self.rows("message", user_id=self.me), [])
        self.assertEqual(self.rows("task", user_id=self.me), [])
        after = self.row("approval", id=approval)
        self.assertEqual((after["status"], after["decided_at"]), ("pending", None))
        self.assertIn("nothing was sent", after["last_error"])
        self.assertEqual(self.rows("outbox", user_id=self.me), [])
        self.assertEqual(self.rows("job", user_id=self.me), [])
        self.assertEqual(self.row("agent_run", user_id=self.me)["status"], "failed")

    def test_quote(self):
        thread, deal = self.conversation(self.me)
        quote = self.quote(self.me, deal)
        approval = self.approval(
            self.me, "send_quote", quote_id=quote, deal_id=deal, thread_id=thread, body="Q",
            total=1200.5,
        )

        with patch("clockwork.executor.write_task", side_effect=BROKEN):
            res = self.say_yes(approval)

        self.assert_failed_cleanly(approval, res)
        self.assertEqual(self.row("quote", id=quote)["status"], "draft")
        self.assertEqual(self.row("deal", id=deal)["stage"], "new")

        # and the same click works once the fault is gone
        self.assertEqual(self.say_yes(approval).status_code, 202)
        self.assertEqual(len(self.rows("message", thread_id=thread)), 1)
        self.assertIsNone(self.row("approval", id=approval)["last_error"])

    def test_invoice(self):
        thread, deal = self.conversation(self.me)
        invoice = self.invoice(self.me, deal)
        approval = self.approval(
            self.me, "send_invoice", invoice_id=invoice, deal_id=deal, thread_id=thread, body="I"
        )

        with patch("clockwork.executor.write_task", side_effect=BROKEN):
            res = self.say_yes(approval)

        self.assert_failed_cleanly(approval, res)
        self.assertEqual(self.row("invoice", id=invoice)["status"], "draft")

    def test_chase(self):
        thread, deal = self.conversation(self.me)
        invoice = self.invoice(self.me, deal, status="sent")
        approval = self.approval(
            self.me, "send_payment_chase", invoice_id=invoice, thread_id=thread, body="C"
        )

        with patch("clockwork.executor.write_task", side_effect=BROKEN):
            res = self.say_yes(approval)

        self.assert_failed_cleanly(approval, res)
        self.assertEqual(self.row("invoice", id=invoice)["chase_count"], 0)

    def test_pitch_for_a_missing_opportunity(self):
        approval = self.approval(self.me, "send_pitch", opportunity_id=NOWHERE, body="Hi")

        res = self.say_yes(approval)

        self.assert_failed_cleanly(approval, res)
        self.assertEqual(self.rows("thread", user_id=self.me), [])
        self.assertEqual(self.rows("deal", user_id=self.me), [])


class ConcurrentDecisionTest(DatabaseTest):
    def test_approving_many_times_at_once_sends_once(self):
        for _ in range(5):
            thread, _ = self.conversation(self.me)
            approval = self.approval(self.me, "send_email", thread_id=thread, body="Hello")
            path = f"/approvals/{approval}/approve"

            codes = self.at_once(*[lambda p=path: self.post(p).status_code] * 6)

            self.assertEqual(sorted(codes), [202] + [409] * 5)
            self.end_hold(approval)
            self.assertIsNone(self.end_hold(approval), "one yes, one job")
            self.assertEqual(len(self.rows("message", thread_id=thread)), 1)
            self.assertEqual(len(self.rows("outbox", approval_id=approval)), 1)

    def test_approve_and_reject_at_once_agree(self):
        for _ in range(10):
            thread, _ = self.conversation(self.me)
            approval = self.approval(self.me, "send_email", thread_id=thread, body="Hello")
            path = f"/approvals/{approval}"

            codes = self.at_once(
                lambda p=path: self.post(f"{p}/approve").status_code,
                lambda p=path: self.post(f"{p}/reject").status_code,
            )

            self.assertIn(sorted(codes), ([202, 409], [200, 409]))
            self.end_hold(approval)
            sent = len(self.rows("message", thread_id=thread))
            status = self.row("approval", id=approval)["status"]
            self.assertEqual((status, sent), ("approved", 1) if codes[0] == 202 else ("rejected", 0))


class DecideTest(DatabaseTest):
    def test_reject_has_no_side_effect(self):
        thread, _ = self.conversation(self.me)
        approval = self.approval(self.me, "send_email", thread_id=thread, body="Hello")

        self.assertEqual(self.post(f"/approvals/{approval}/reject").json(), {"status": "rejected"})

        self.assertEqual(self.rows("message", thread_id=thread), [])
        self.assertEqual(self.row("approval", id=approval)["status"], "rejected")
        self.assertEqual(self.post(f"/approvals/{approval}/approve").status_code, 409)

    def test_edit_merges_into_the_payload(self):
        thread, _ = self.conversation(self.me)
        approval = self.approval(self.me, "send_email", thread_id=thread, body="Hello")

        res = self.call("PATCH", f"/approvals/{approval}", json={"payload": {"body": "Edited"}})

        self.assertEqual(res.json()["payload"], {"thread_id": thread, "body": "Edited"})
        self.say_yes(approval)
        late = self.call("PATCH", f"/approvals/{approval}", json={"payload": {"body": "Late"}})
        self.assertEqual(late.status_code, 409)
        self.assertEqual(self.row("message", thread_id=thread)["body"], "Edited")

    def test_only_the_words_of_a_letter_can_be_edited(self):
        thread, deal = self.conversation(self.me)
        payload = {"thread_id": thread, "deal_id": deal, "body": "Hello", "total": 100}
        approval = self.approval(self.me, "send_quote", **payload)
        for changes in (
            {"total": 1}, {"thread_id": deal, "body": "x"}, {"note": "x"},
            {"body": ""}, {"body": " \n"}, {"body": None}, {"body": ["x"]}, {},
        ):
            with self.subTest(changes):
                res = self.call("PATCH", f"/approvals/{approval}", json={"payload": changes})
                self.assertEqual(res.status_code, 422, res.text)
        self.assertEqual(self.row("approval", id=approval)["payload"], payload)


class TenancyTest(DatabaseTest):
    """One workspace cannot decide on, or write into, another's records."""

    def test_another_workspaces_approval_is_not_found(self):
        thread, _ = self.conversation(self.other)
        approval = self.approval(self.other, "send_email", thread_id=thread, body="Hello")

        for res in (
            self.post(f"/approvals/{approval}/approve"),
            self.post(f"/approvals/{approval}/reject"),
            self.call("PATCH", f"/approvals/{approval}", json={"payload": {"body": "x"}}),
        ):
            self.assertEqual(res.status_code, 404)
        self.assertEqual(self.row("approval", id=approval)["status"], "pending")

    def test_a_payload_cannot_point_at_another_workspaces_thread(self):
        theirs, _ = self.conversation(self.other)
        approval = self.approval(self.me, "send_email", thread_id=theirs, body="Hello")

        res = self.say_yes(approval)

        self.assertEqual(res.status_code, 202)
        self.assertEqual(self.row("approval", id=approval)["status"], "pending")
        self.assertEqual(self.rows("message", thread_id=theirs), [])
        self.assertIsNone(self.row("thread", id=theirs)["last_message_at"])

    def test_a_payload_cannot_take_over_another_workspaces_task(self):
        my_thread, _ = self.conversation(self.me)
        _, their_deal = self.conversation(self.other)
        invoice = self.invoice(self.other, their_deal, status="draft")
        task = self.insert(
            "task", user_id=self.other, kind="invoice_chase", subject_type="invoice",
            subject_id=invoice, due_at="2099-01-01T00:00:00Z",
            idempotency_key=f"invoice_chase:invoice:{invoice}",
        )
        approval = self.approval(
            self.me, "send_invoice", invoice_id=invoice, thread_id=my_thread, body="I"
        )

        res = self.say_yes(approval)

        self.assertEqual(res.status_code, 202)
        self.assertEqual(self.row("approval", id=approval)["status"], "pending")
        kept = self.row("task", id=task)
        self.assertEqual((str(kept["user_id"]), kept["due_at"].year), (self.other, 2099))
        self.assertEqual(self.row("invoice", id=invoice)["status"], "draft")
