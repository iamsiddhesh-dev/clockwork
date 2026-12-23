"""What Today lists as waiting for the freelancer, in what order, and what
takes a thing off the list. And what is unread."""

from datetime import datetime

from clockwork.db import as_user, transaction
from clockwork.demo import seed
from clockwork.repo import threads
from tests.integration.base import DatabaseTest
from tests.integration.test_reads import ago, ahead


class TodayTest(DatabaseTest):
    def today(self) -> dict:
        res = self.call("GET", "/today")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def needs(self) -> list[tuple[str, str]]:
        return [(n["kind"], n["name"]) for n in self.today()["needs"]]

    def wrote(self, thread: str, direction: str = "inbound", **values) -> str:
        return self.insert(
            "message", user_id=self.me, thread_id=thread, direction=direction, body="Hi", **values
        )

    def client(self, name: str = "Dana", **deal) -> tuple[str, str]:
        thread, made = self.conversation(self.me, **deal)
        self.db.execute("update thread set contact_name = %s where id = %s", [name, thread])
        return thread, made

    def summary(self) -> dict:
        return self.call("GET", "/summary").json()


class NeedsTest(TodayTest):
    def test_whoever_has_waited_longest_comes_first(self):
        asked, _ = self.client("Asked")
        self.wrote(asked, sent_at=ago(days=5))
        self.approval(self.me, "send_email", thread_id=asked, body="An answer")
        late, deal = self.client("Late")
        self.invoice(self.me, deal, status="sent", due_at=ago(days=14))
        fresh, _ = self.client("Fresh")
        self.wrote(fresh, sent_at=ago(hours=1))
        self.assertEqual(self.needs(), [("late", "Late"), ("letter", "Asked"), ("answer", "Fresh")])

    def test_a_client_who_wrote_last_waits_until_something_is_done(self):
        thread, _ = self.client()
        message = self.wrote(thread, sent_at=ago(days=5))
        self.assertEqual(self.needs(), [("answer", "Dana")])
        # Reading it is not answering it.
        self.call("POST", f"/threads/{thread}/read", json={"message_id": message})
        self.assertEqual(self.needs(), [("answer", "Dana")])

        # The agent is on it.
        run = self.insert(
            "agent_run", user_id=self.me, trigger_type="message", limited_to_thread=thread
        )
        self.assertEqual(self.needs(), [])
        self.assertEqual([w["name"] for w in self.today()["working"]], ["Dana"])
        # It found nothing to say, and that has been read.
        self.db.execute(
            "update agent_run set status = 'completed', completed_at = now() where id = %s", [run]
        )
        self.assertEqual(self.needs(), [])
        # Another message is another matter.
        self.wrote(thread)
        self.assertEqual(self.needs(), [("answer", "Dana")])

    def test_a_draft_takes_the_place_of_the_message_until_it_is_turned_down(self):
        thread, _ = self.client()
        message = self.wrote(thread, sent_at=ago(days=1))
        card = self.approval(self.me, "send_email", thread_id=thread, body="Hello")
        self.assertEqual(self.needs(), [("letter", "Dana")])
        self.post(f"/approvals/{card}/approve")
        self.assertEqual(self.needs(), [])
        self.assertEqual([w["kind"] for w in self.today()["working"]], ["sending"])
        self.post(f"/approvals/{card}/undo")
        self.assertEqual(self.needs(), [("letter", "Dana")])
        self.post(f"/approvals/{card}/reject")
        self.call("POST", f"/threads/{thread}/read", json={"message_id": message})
        self.assertEqual(self.needs(), [], "read, and turned down")

    def test_finished_work_and_answered_clients_are_left_out(self):
        won, _ = self.client(stage="won")
        self.wrote(won)
        answered, _ = self.client()
        self.wrote(answered, sent_at=ago(days=2))
        self.wrote(answered, "outbound", sent_at=ago(days=1))
        self.assertEqual(self.needs(), [])

    def test_spam_is_mentioned_once(self):
        thread, _ = self.client("Seller")
        self.db.execute("update thread set spam_reason = 'an advert' where id = %s", [thread])
        message = self.wrote(thread)
        self.assertEqual(self.needs(), [("spam", "Seller")])
        self.call("POST", f"/threads/{thread}/read", json={"message_id": message})
        self.assertEqual(self.needs(), [])

    def test_a_late_invoice_with_a_check_scheduled_looks_after_itself(self):
        _, deal = self.client()
        invoice = self.invoice(self.me, deal, status="sent", due_at=ago(days=3))
        self.assertEqual(self.needs(), [("late", "Dana")])
        self.insert(
            "task", user_id=self.me, kind="invoice_chase", subject_type="invoice",
            subject_id=invoice, due_at=ahead(days=2), idempotency_key="k",
        )
        self.assertEqual(self.needs(), [])
        [next_up] = self.today()["upcoming"]
        self.assertEqual(
            (next_up["name"], next_up["about"], next_up["amount"]), ("Dana", "INV-0001", 1200.5)
        )

    def test_a_yes_from_the_client_asks_for_an_invoice(self):
        _, deal = self.client()
        quote = self.quote(self.me, deal, status="accepted")
        self.assertEqual(self.needs(), [("to_invoice", "Dana")])
        self.invoice(self.me, deal, quote_id=quote, status="sent", due_at=ahead(days=9))
        self.assertEqual(self.needs(), [])

    def test_what_broke(self):
        thread, _ = self.client()
        self.approval(self.me, "send_email", thread_id=thread, body="Hello")
        self.db.execute("update approval set status = 'failed' where user_id = %s", [self.me])
        # The letter's own job is not a second thing to look at.
        for kind in ("deliver_letter", "sync_sources", "draft_pitch"):
            self.insert("job", user_id=self.me, kind=kind, status="dead", finished_at=ago(days=0))
        self.insert_mailbox("lapsed")
        found = {n["kind"]: n for n in self.today()["needs"]}
        self.assertEqual(set(found), {"undelivered", "gave_up", "mailbox"})
        self.assertEqual(found["gave_up"]["count"], 2)

    def insert_mailbox(self, status: str) -> None:
        self.db.execute(
            "insert into mailbox (user_id, email, refresh_token, status) values (%s, %s, 'x', %s)",
            [self.me, "me@example.com", status],
        )

    def test_a_pitch_is_known_by_who_posted_it(self):
        posting = self.insert(
            "opportunity", user_id=self.me, external_id="x", title="Billing", author="Fenwick",
            fit_score=86,
        )
        self.approval(self.me, "send_pitch", opportunity_id=posting, body="Hi")
        [need] = self.today()["needs"]
        self.assertEqual((need["name"], need["about"], need["fit_score"]), ("Fenwick", "Billing", 86))

    def test_only_this_workspace(self):
        thread, _ = self.conversation(self.other)
        self.insert("message", user_id=self.other, thread_id=thread, direction="inbound", body="x")
        self.approval(self.other, "send_email", thread_id=thread, body="x")
        shown = self.today()
        self.assertEqual((shown["needs"], shown["working"]), ([], []))


class FirstDayTest(TodayTest):
    def test_until_there_is_anyone_to_write_to(self):
        self.insert("opportunity", user_id=self.me, external_id="a", title="A", fit_score=80)
        self.insert("opportunity", user_id=self.me, external_id="b", title="B", fit_score=20)
        first = self.today()["first_day"]
        self.assertEqual((first["leads"], first["strong"]), (2, 1))
        self.assertFalse(first["mailbox_connected"])
        self.client()
        self.assertIsNone(self.today()["first_day"])

    def test_the_demo_has_someone_waiting(self):
        with as_user(self.me), transaction() as conn:
            seed(conn, self.me)
        self.assertEqual(self.needs(), [("late", "Morgan Lee"), ("answer", "Priya Shah")])
        self.assertEqual(self.summary()["unread"], 1)


class UnreadTest(TodayTest):
    def read(self, thread: str, message: str, user: str | None = None) -> None:
        res = self.call("POST", f"/threads/{thread}/read", json={"message_id": message}, user=user)
        self.assertEqual(res.status_code, 204, res.text)

    def test_a_message_is_unread_until_its_conversation_is_opened(self):
        thread, _ = self.client()
        self.assertEqual(self.summary()["unread"], 0)
        first = self.wrote(thread)
        self.assertEqual(self.summary()["unread"], 1)
        self.assertTrue(self.call("GET", "/threads").json()[0]["unread"])
        self.read(thread, first)
        self.assertEqual(self.summary()["unread"], 0)
        self.wrote(thread, "outbound")
        self.assertEqual(self.summary()["unread"], 0, "our own letter is no news")

    def test_one_that_arrived_after_the_page_was_drawn_stays_unread(self):
        thread, _ = self.client()
        shown = self.wrote(thread)
        later = self.wrote(thread)
        self.read(thread, shown)
        self.assertEqual(self.summary()["unread"], 1)
        self.read(thread, later)
        self.read(thread, shown)  # an older tab
        self.assertEqual(self.summary()["unread"], 0)

    def test_an_email_older_than_the_last_look_is_still_news(self):
        """Gmail had it at noon, it was opened at one, and we saw it at two."""
        thread, _ = self.client()
        self.read(thread, self.wrote(thread))
        with as_user(self.me), transaction() as conn:
            threads.lock(conn, thread, user_id=self.me)
            threads.add_received(
                conn, thread, user_id=self.me, body="Late", gmail_message_id="g1",
                sender=None, sent_at=datetime.fromisoformat(ago(hours=1)),
            )
        self.assertEqual(self.summary()["unread"], 1)

    def test_nobody_else_can_mark_it(self):
        thread, _ = self.client()
        message = self.wrote(thread)
        self.read(thread, message, user=self.other)
        self.assertEqual(self.summary()["unread"], 1)


class SummaryTest(TodayTest):
    def test_the_marks_on_the_clock(self):
        thread, deal = self.client()
        self.wrote(thread, sent_at=ago(days=3))
        self.wrote(thread, sent_at=ago(days=30))
        self.approval(self.me, "send_quote", thread_id=thread, body="Q")
        self.insert(
            "task", user_id=self.me, kind="follow_up", subject_type="thread", subject_id=thread,
            due_at=ahead(days=2), idempotency_key="near",
        )
        self.insert(
            "task", user_id=self.me, kind="follow_up", subject_type="thread", subject_id=thread,
            due_at=ahead(days=20), idempotency_key="far",
        )
        marks = self.summary()["moments"]
        self.assertEqual(
            sorted((m["kind"], m["action"], m["name"]) for m in marks),
            [("letter", "send_quote", "Dana"), ("next", "follow_up", "Dana"), ("received", None, "Dana")],
        )

    def test_the_counts(self):
        _, deal = self.client()
        self.invoice(self.me, deal, status="sent", due_at=ago(days=1))
        self.invoice(self.me, deal, status="sent", number="B", due_at=ahead(days=1))
        self.insert("job", user_id=self.me, kind="sync_sources", status="dead", finished_at=ago(days=0))
        shown = self.summary()
        self.assertEqual((shown["late"], shown["failed"], shown["unread"]), (1, 1, 0))


class LetterPageTest(TodayTest):
    def letter(self, card: str) -> dict:
        res = self.call("GET", f"/approvals/{card}")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_a_letter_comes_with_what_was_said_before_it(self):
        thread, deal = self.client(intent="Billing")
        self.wrote(thread)
        quote = self.quote(self.me, deal)
        card = self.approval(
            self.me, "send_quote", thread_id=thread, deal_id=deal, quote_id=quote, body="Q"
        )
        shown = self.letter(card)
        self.assertEqual(shown["approval"]["amount"], 1200.5)
        self.assertEqual(shown["approval"]["contact_name"], "Dana")
        self.assertIn("transport", shown["approval"]["delivery"])
        self.assertEqual((shown["deal"]["id"], len(shown["messages"])), (deal, 1))
        for status in ("rejected", "failed"):  # any state, not only waiting ones
            self.db.execute("update approval set status = %s where id = %s", [status, card])
            self.assertEqual(self.letter(card)["approval"]["status"], status)

    def test_a_pitch_shows_the_posting_and_then_the_conversation_it_opened(self):
        posting = self.insert("opportunity", user_id=self.me, external_id="x", title="Billing")
        card = self.approval(self.me, "send_pitch", opportunity_id=posting, body="Hi")
        shown = self.letter(card)
        self.assertEqual((shown["thread"], shown["messages"]), (None, []))
        self.assertEqual(shown["opportunity"]["title"], "Billing")
        self.say_yes(card)
        self.assertEqual([m["body"] for m in self.letter(card)["messages"]], ["Hi"])
