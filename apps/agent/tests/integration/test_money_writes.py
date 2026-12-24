"""Recording what a client did, and drafting quotes and invoices."""

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import psycopg

from clockwork.repo import approvals, invoices
from clockwork.schemas import QuoteDraft, QuoteLineItem
from tests.integration.base import LOCAL_DATABASE_URL, DatabaseTest

BROKEN = RuntimeError("the database went away")
LINES = [{"description": "Build", "amount": 1200.5}]


def quote_draft(*_, **__):
    return SimpleNamespace(
        structured_output=QuoteDraft(
            line_items=[QuoteLineItem(description="Build", quantity=10, unit="hour", unit_price=60)],
            timeline="2 weeks",
            assumptions=["hosting exists"],
            exclusions=[],
            covering_note="Here is the quote.",
            rationale="Priced at the stated rate.",
        )
    )


class QuoteDecisionTest(DatabaseTest):
    def sent_quote(self) -> tuple[str, str, str]:
        _, deal = self.conversation(self.me, stage="quoted")
        quote = self.quote(self.me, deal, status="sent")
        task = self.insert(
            "task", user_id=self.me, kind="quote_chase", subject_type="quote", subject_id=quote,
            due_at="2099-01-01T00:00:00Z", idempotency_key=f"quote_chase:quote:{quote}",
        )
        return deal, quote, task

    def test_accepted_stops_the_check_in(self):
        deal, quote, task = self.sent_quote()
        res = self.post(f"/quotes/{quote}/accepted")
        self.assertEqual((res.status_code, res.json()["status"]), (200, "accepted"))
        self.assertEqual(self.row("task", id=task)["status"], "cancelled")
        self.assertEqual(self.row("deal", id=deal)["stage"], "quoted")

    def test_declined_loses_the_deal(self):
        deal, quote, task = self.sent_quote()
        self.assertEqual(self.post(f"/quotes/{quote}/declined").json()["status"], "declined")
        self.assertEqual(self.row("task", id=task)["status"], "cancelled")
        self.assertEqual(self.row("deal", id=deal)["stage"], "lost")

    def test_accept_and_decline_at_once_agree(self):
        for _ in range(10):
            deal, quote, _ = self.sent_quote()
            codes = self.at_once(
                lambda q=quote: self.post(f"/quotes/{q}/accepted").status_code,
                lambda q=quote: self.post(f"/quotes/{q}/declined").status_code,
            )
            self.assertEqual(sorted(codes), [200, 409])
            expected = ("accepted", "quoted") if codes[0] == 200 else ("declined", "lost")
            self.assertEqual(
                (self.row("quote", id=quote)["status"], self.row("deal", id=deal)["stage"]), expected
            )

    def test_a_draft_or_someone_elses_quote_is_refused(self):
        _, deal = self.conversation(self.me)
        self.assertEqual(self.post(f"/quotes/{self.quote(self.me, deal)}/accepted").status_code, 409)
        _, theirs = self.conversation(self.other)
        quote = self.quote(self.other, theirs, status="sent")
        self.assertEqual(self.post(f"/quotes/{quote}/accepted").status_code, 404)


class InvoicePaidTest(DatabaseTest):
    def overdue(self) -> tuple[str, str, str, str]:
        thread, deal = self.conversation(self.me, stage="quoted")
        invoice = self.invoice(self.me, deal, status="sent", number=f"INV-{deal[:8]}")
        task = self.insert(
            "task", user_id=self.me, kind="invoice_chase", subject_type="invoice",
            subject_id=invoice, due_at="2099-01-01T00:00:00Z",
            idempotency_key=f"invoice_chase:invoice:{invoice}",
        )
        chase = self.approval(
            self.me, "send_payment_chase", invoice_id=invoice, thread_id=thread, body="C"
        )
        return deal, invoice, task, chase

    def test_paid_closes_everything_about_the_invoice(self):
        deal, invoice, task, chase = self.overdue()
        _, _, other_task, other_chase = self.overdue()

        res = self.post(f"/invoices/{invoice}/paid")

        self.assertEqual((res.status_code, res.json()["status"]), (200, "paid"))
        self.assertEqual(self.row("deal", id=deal)["stage"], "won")
        self.assertEqual(self.row("task", id=task)["status"], "cancelled")
        self.assertEqual(self.row("approval", id=chase)["status"], "rejected")
        self.assertEqual(self.row("task", id=other_task)["status"], "pending")
        self.assertEqual(self.row("approval", id=other_chase)["status"], "pending")
        self.assertEqual(self.post(f"/invoices/{invoice}/paid").status_code, 200)

    def test_paying_while_a_reminder_is_approved_leaves_no_chase_armed(self):
        for _ in range(10):
            _, invoice, task, chase = self.overdue()
            paid, approved = self.at_once(
                lambda i=invoice: self.post(f"/invoices/{i}/paid").status_code,
                lambda c=chase: self.say_yes(c).status_code,
            )
            self.assertEqual(paid, 200)
            self.assertIn(approved, (202, 409))
            self.assertEqual(self.row("invoice", id=invoice)["status"], "paid")
            self.assertEqual(self.row("task", id=task)["status"], "cancelled")

    def test_a_yes_that_lands_while_it_is_being_marked_paid_does_not_deadlock(self):
        # The yes commits just after the mark looked for held reminders, and a
        # worker starts on it while the mark holds the reminder's card.
        _, invoice, _, chase = self.overdue()
        look, lock = approvals.live_chases, invoices.lock
        yes, carried = [], []

        with ThreadPoolExecutor(1) as pool:
            def looked(*args, **kw):
                found = look(*args, **kw)
                if not yes:
                    yes.append(self.post(f"/approvals/{chase}/approve").status_code)
                return found

            def locked(*args, **kw):
                if not carried:
                    carried.append(pool.submit(self.end_hold, chase))
                    self.wait_for_a_blocked_query()
                return lock(*args, **kw)

            with patch("clockwork.payments.approvals.live_chases", looked), \
                 patch("clockwork.payments.invoices.lock", locked), \
                 self.assertNoLogs("clockwork.worker", "WARNING"):  # it may be the one refused
                paid = self.post(f"/invoices/{invoice}/paid").status_code
                carried[0].result(timeout=20)

        self.assertEqual((yes, paid), ([202], 200))
        self.assertEqual(self.row("approval", id=chase)["status"], "rejected")
        self.assertEqual(self.rows("outbox", approval_id=chase), [])

    def wait_for_a_blocked_query(self) -> None:
        # Not self.db: the worker's side of the test may be the one waiting on it.
        with psycopg.connect(LOCAL_DATABASE_URL, autocommit=True) as own:
            for _ in range(100):
                if own.execute(
                    "select 1 from pg_stat_activity where wait_event_type = 'Lock' "
                    "and datname = current_database()"
                ).fetchone():
                    return
                time.sleep(0.05)
        self.fail("the worker never met the mark")


class DraftTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam", payment_terms="net 14")
        self.thread, self.deal = self.conversation(self.me)

    def quoted(self) -> dict:
        res = self.post(f"/deals/{self.deal}/quote")
        self.assertEqual(res.status_code, 202, res.text)
        self.drain()
        return self.row("agent_run", id=res.json()["run_id"])

    def test_a_quote_is_not_left_behind_without_its_card(self):
        with patch("clockwork.tools.money.invoke_model", quote_draft):
            with patch("clockwork.tools.money.create_approval", side_effect=BROKEN):
                self.assertEqual(self.quoted()["status"], "failed")
            self.assertEqual(self.rows("quote", user_id=self.me), [])

            run = self.quoted()

        self.assertEqual(run["status"], "completed")
        self.assertIn("600.0", run["outcome"])
        self.assertEqual(self.row("approval", user_id=self.me)["action_type"], "send_quote")

    def test_quoting_a_deal_twice_at_once_writes_one_quote(self):
        path = f"/deals/{self.deal}/quote"
        answers = self.at_once(*[lambda: self.post(path)] * 4)
        self.assertEqual([a.status_code for a in answers], [202] * 4)
        self.assertEqual(len({a.json()["run_id"] for a in answers}), 1)
        with patch("clockwork.tools.money.invoke_model", quote_draft):
            self.drain()
        self.assertEqual(len(self.rows("quote", user_id=self.me)), 1)
        # and once it is written, asking again is refused at once
        self.assertEqual(self.post(path).status_code, 400)

    def test_an_invoice_is_not_left_behind_without_its_card(self):
        quote = self.quote(self.me, self.deal, status="accepted", line_items=LINES)
        with patch("clockwork.tools.money.create_approval", side_effect=BROKEN):
            self.assertEqual(self.post(f"/quotes/{quote}/invoice").status_code, 500)
        self.assertEqual(self.rows("invoice", user_id=self.me), [])

        res = self.post(f"/quotes/{quote}/invoice")

        self.assertEqual((res.status_code, res.json().get("number")), (200, "INV-0001"), res.text)
        self.assertEqual(res.json()["amount"], 1200.5)

    def test_invoicing_a_quote_twice_at_once_raises_one_invoice(self):
        path = f"/quotes/{self.quote(self.me, self.deal, status='accepted')}/invoice"
        codes = self.at_once(*[lambda: self.post(path).status_code] * 4)
        self.assertEqual(len(self.rows("invoice", user_id=self.me)), 1)
        self.assertEqual(sorted(codes), [200, 400, 400, 400])


class RejectedDraftTest(DatabaseTest):
    """Rejecting the card that would have sent a quote or an invoice closes the
    draft, so the deal can be quoted or invoiced again."""

    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam", payment_terms="net 14")
        _, self.deal = self.conversation(self.me)

    def test_a_deal_can_be_quoted_again_after_its_quote_is_rejected(self):
        path = f"/deals/{self.deal}/quote"
        with patch("clockwork.tools.money.invoke_model", quote_draft):
            self.assertEqual(self.post(path).status_code, 202)
            self.drain()
            card = self.row("approval", user_id=self.me)
            self.assertEqual(self.post(f"/approvals/{card['id']}/reject").status_code, 200)
            self.assertEqual(self.post(path).status_code, 202)
            self.drain()
        statuses = sorted(q["status"] for q in self.rows("quote", user_id=self.me))
        self.assertEqual(statuses, ["draft", "void"])

    def test_the_trace_records_a_rejection_as_one(self):
        card = self.approval(self.me, "send_quote")
        self.assertEqual(self.post(f"/approvals/{card}/reject").status_code, 200)
        step = self.row("agent_event", user_id=self.me)
        self.assertEqual(step["tool_name"], "reject_send_quote")

    def test_a_quote_can_be_invoiced_again_after_its_invoice_is_rejected(self):
        quote = self.quote(self.me, self.deal, status="accepted", line_items=LINES)
        first = self.post(f"/quotes/{quote}/invoice").json()
        self.assertEqual(self.post(f"/approvals/{first['approval_id']}/reject").status_code, 200)
        again = self.post(f"/quotes/{quote}/invoice")
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(self.row("invoice", id=first["invoice_id"])["status"], "void")
        # the number a client may have been shown is not used twice
        self.assertEqual(again.json()["number"], "INV-0002")

    def test_invoices_raised_at_the_same_moment_get_their_own_numbers(self):
        quotes = []
        for _ in range(4):
            _, deal = self.conversation(self.me)
            quotes.append(self.quote(self.me, deal, status="accepted", line_items=LINES))
        answers = self.at_once(*(lambda q=q: self.post(f"/quotes/{q}/invoice") for q in quotes))
        self.assertEqual([a.status_code for a in answers], [200] * 4)
        self.assertEqual(
            sorted(a.json()["number"] for a in answers),
            ["INV-0001", "INV-0002", "INV-0003", "INV-0004"],
        )

    def test_rejecting_leaves_what_was_already_sent_alone(self):
        quote = self.quote(self.me, self.deal, status="sent")
        card = self.approval(self.me, "send_quote", quote_id=quote)
        self.assertEqual(self.post(f"/approvals/{card}/reject").status_code, 200)
        self.assertEqual(self.row("quote", id=quote)["status"], "sent")

    def test_a_card_naming_another_workspaces_draft_leaves_it_alone(self):
        _, theirs = self.conversation(self.other)
        quote = self.quote(self.other, theirs)
        card = self.approval(self.me, "send_quote", quote_id=quote)
        self.assertEqual(self.post(f"/approvals/{card}/reject").status_code, 200)
        self.assertEqual(self.row("quote", id=quote)["status"], "draft")

    def test_the_migration_closes_drafts_that_were_already_stuck(self):
        def draft(number: str, *cards: str) -> tuple[str, str]:
            quote = self.quote(self.me, self.deal)
            invoice = self.invoice(self.me, self.deal, number=number)
            for status in cards:
                for action, key, value in (
                    ("send_quote", "quote_id", quote), ("send_invoice", "invoice_id", invoice),
                ):
                    self.insert("approval", user_id=self.me, action_type=action, risk="high",
                                status=status, payload={key: value})
            return quote, invoice

        stuck = [draft("A", "rejected"), draft("B", "failed"), draft("C")]
        live = [draft("D", "pending"), draft("E", "rejected", "pending")]
        sql = Path(__file__).parents[2] / "db" / "012_close_rejected_drafts.sql"
        self.db.execute(sql.read_text(encoding="utf-8"))

        for expected, pairs in (("void", stuck), ("draft", live)):
            for quote, invoice in pairs:
                self.assertEqual(self.row("quote", id=quote)["status"], expected)
                self.assertEqual(self.row("invoice", id=invoice)["status"], expected)
