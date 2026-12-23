"""The Clients, Money and Activity pages, and a single lead: what they read,
and that they agree with Today."""

from tests.integration.base import DatabaseTest
from tests.integration.test_reads import ago, ahead


class ListsTest(DatabaseTest):
    def get(self, path: str) -> dict:
        res = self.call("GET", path)
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def client(self, name: str, **deal) -> tuple[str, str]:
        thread, made = self.conversation(self.me, **deal)
        self.db.execute("update thread set contact_name = %s where id = %s", [name, thread])
        return thread, made

    def wrote(self, thread: str, direction: str = "inbound", **values) -> str:
        return self.insert(
            "message", user_id=self.me, thread_id=thread, direction=direction, body="Hi", **values
        )

    def states(self) -> dict[str, str]:
        return {row["name"]: row["state"] for row in self.get("/clients")["rows"]}


class ClientsTest(ListsTest):
    def test_each_client_says_where_they_stand(self):
        asked, _ = self.client("Asked")
        self.wrote(asked)
        ready, _ = self.client("Ready")
        self.approval(self.me, "send_email", thread_id=ready, body="A")
        _, late = self.client("Late")
        self.invoice(self.me, late, status="sent", due_at=ago(days=3))
        _, owing = self.client("Owing")
        self.invoice(self.me, owing, status="sent", number="INV-0002", due_at=ahead(days=3))
        _, paid = self.client("Paid", stage="won")
        self.invoice(self.me, paid, status="paid", number="INV-0003")
        _, said_yes = self.client("Yes", stage="quoted")
        self.quote(self.me, said_yes, status="accepted")
        _, quoted = self.client("Quoted", stage="quoted")
        self.quote(self.me, quoted, status="sent")
        self.client("Silent")
        self.assertEqual(self.states(), {
            "Asked": "answer", "Ready": "letter", "Late": "late", "Owing": "owing",
            "Paid": "paid", "Yes": "to_invoice", "Quoted": "quoted", "Silent": "new",
        })

    def test_it_agrees_with_today_about_who_is_waiting(self):
        thread, _ = self.client("Dana")
        self.wrote(thread, sent_at=ago(days=1))
        card = self.approval(self.me, "send_email", thread_id=thread, body="Hello")
        self.assertEqual(self.states(), {"Dana": "letter"})
        self.post(f"/approvals/{card}/approve")
        self.assertEqual(self.states(), {"Dana": "sending"})
        self.post(f"/approvals/{card}/undo")
        self.assertEqual(self.states(), {"Dana": "letter"})

    def test_a_client_page_has_their_letter_money_and_words(self):
        thread, deal = self.client("Dana", stage="quoted")
        self.wrote(thread)
        invoice = self.invoice(self.me, deal, status="sent", due_at=ago(days=2))
        card = self.approval(
            self.me, "send_payment_chase", invoice_id=invoice, thread_id=thread, body="C"
        )
        page = self.get(f"/clients/{thread}")
        self.assertEqual(page["letter"]["approval"]["id"], card)
        self.assertEqual([m["id"] for m in page["money"]], [invoice])
        self.assertEqual(len(page["messages"]), 1)
        self.assertEqual(page["client"]["state"], "letter")

    def test_a_no_can_be_taken_back_from_the_client_until_something_is_said(self):
        thread, _ = self.client("Dana")
        card = self.approval(self.me, "send_email", thread_id=thread, body="Hello")
        self.post(f"/approvals/{card}/reject")
        self.assertEqual(self.get(f"/clients/{thread}")["letter"]["approval"]["id"], card)
        self.wrote(thread)
        self.assertIsNone(self.get(f"/clients/{thread}")["letter"])

    def test_a_reminder_called_off_by_payment_is_not_offered_again(self):
        thread, deal = self.client("Dana", stage="quoted")
        invoice = self.invoice(self.me, deal, status="sent", due_at=ago(days=2))
        self.approval(
            self.me, "send_payment_chase", invoice_id=invoice, thread_id=thread, body="C"
        )
        self.post(f"/invoices/{invoice}/paid")
        self.assertIsNone(self.get(f"/clients/{thread}")["letter"])

    def test_work_with_no_open_quote_can_be_quoted(self):
        thread, deal = self.client("Dana", stage="qualified")
        self.assertTrue(self.get(f"/clients/{thread}")["can_quote"])
        self.quote(self.me, deal, status="sent")
        self.assertFalse(self.get(f"/clients/{thread}")["can_quote"])

    def test_invoiced_work_is_not_priced_again(self):
        thread, deal = self.client("Dana", stage="qualified")
        self.invoice(self.me, deal, status="sent")
        self.assertFalse(self.get(f"/clients/{thread}")["can_quote"])


class MoneyTest(ListsTest):
    def test_invoices_and_the_quotes_not_yet_invoiced(self):
        _, a = self.client("A")
        invoiced = self.quote(self.me, a, status="accepted")
        invoice = self.invoice(self.me, a, status="sent", quote_id=invoiced)
        _, b = self.client("B")
        sent = self.quote(self.me, b, status="sent")
        _, c = self.client("C")
        self.quote(self.me, c, status="draft")  # no letter: nothing can come of it
        rows = self.get("/money")["rows"]
        self.assertEqual({r["id"] for r in rows}, {invoice, sent})

    def test_a_draft_is_listed_while_its_letter_waits(self):
        thread, deal = self.client("A")
        quote = self.quote(self.me, deal, status="draft")
        self.approval(self.me, "send_quote", quote_id=quote, thread_id=thread, body="Q")
        [row] = self.get("/money")["rows"]
        self.assertEqual((row["name"], row["letter_status"]), ("A", "pending"))


class ActivityTest(ListsTest):
    def run_about(self, ref: str, **values) -> str:
        return self.insert(
            "agent_run", user_id=self.me, trigger_type="manual", trigger_ref=ref, **values
        )

    def test_a_run_says_who_it_was_about(self):
        thread, deal = self.client("Dana")
        quote = self.quote(self.me, deal, status="sent")
        invoice = self.invoice(self.me, deal, status="sent")
        card = self.approval(self.me, "send_email", thread_id=thread, body="Hello")
        task = self.insert(
            "task", user_id=self.me, kind="invoice_chase", subject_type="invoice",
            subject_id=invoice, due_at=ahead(days=1),
        )
        for ref in (thread, deal, quote, invoice, card, task):
            run = self.run_about(ref)
            self.assertEqual(self.get(f"/activity/{run}")["name"], "Dana", ref)
        nobody = self.run_about("not-an-id")
        self.assertIsNone(self.get(f"/activity/{nobody}")["name"])
        listed = self.get("/activity?limit=3")
        self.assertEqual((len(listed["rows"]), listed["total"], listed["recent"]), (3, 7, 7))


class LeadTest(ListsTest):
    def lead(self, **values) -> str:
        values = {"external_id": "1", "title": "A role", "status": "scored", "fit_score": 80} | values
        return self.insert("opportunity", user_id=self.me, **values)

    def test_a_dismissed_lead_comes_back_as_it_was(self):
        scored = self.lead()
        unscored = self.lead(external_id="2", status="new", fit_score=None)
        pitched = self.lead(external_id="3", status="pitched")
        self.approval(self.me, "send_pitch", opportunity_id=pitched, body="P")
        for lead, was in ((scored, "scored"), (unscored, "new"), (pitched, "pitched")):
            self.post(f"/opportunities/{lead}/dismiss")
            res = self.post(f"/opportunities/{lead}/restore")
            self.assertEqual((res.status_code, res.json()["status"]), (200, was))
        # Restoring one that stands changes nothing.
        self.assertEqual(self.post(f"/opportunities/{scored}/restore").json()["status"], "scored")

    def test_a_lead_page_has_its_waiting_pitch(self):
        lead = self.lead(status="pitched")
        self.assertIsNone(self.get(f"/opportunities/{lead}")["letter"])
        card = self.approval(self.me, "send_pitch", opportunity_id=lead, body="P")
        self.assertEqual(self.get(f"/opportunities/{lead}")["letter"]["approval"]["id"], card)

    def test_the_count_worth_a_pitch(self):
        self.lead()
        self.lead(external_id="2", fit_score=40)
        self.lead(external_id="3", link_status="gone")
        self.assertEqual(self.get("/opportunities/stats")["worth"], 1)
