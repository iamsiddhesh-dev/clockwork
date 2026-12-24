"""Sending an approved message from the freelancer's Gmail: once, to who the
card said, and not to somebody who asked us to stop.

Against a Gmail faked in this process (tests/fake_gmail.py), which can end the
worker's life before or after any call.
"""

import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from cryptography.fernet import Fernet

from clockwork import gmail, mailbox, worker
from clockwork.config import settings
from clockwork.db import as_user, connection
from clockwork.repo import mailboxes, outbox
from tests import tokens
from tests.fake_gmail import ADDRESS, Died, FakeGmail, connected_to, refusal
from tests.integration.test_requested import RequestedTest

CLIENT = "dana@client.example"
SEND = "POST /drafts/send"


class GmailTest(RequestedTest):
    def setUp(self):
        super().setUp()
        self.google = FakeGmail()
        ctx = connected_to(self.google)
        ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.insert("profile", user_id=self.me, name="Sam Rivers")
        self.thread, self.deal = self.conversation(self.me)
        self.db.execute("update thread set contact_email = %s where id = %s", [CLIENT, self.thread])

    def connect(self, user: str | None = None) -> None:
        user = user or self.me
        with as_user(user), connection() as conn:
            mailboxes.save(
                conn, user_id=user, email=self.google.address,
                refresh_token=mailbox._seal("gmail", user, "refresh"),
            )

    def card(self, action: str = "send_email", body: str = "Hello", **payload) -> str:
        return self.approval(self.me, action, thread_id=self.thread, body=body, **payload)

    def approve(self, card: str | None = None) -> tuple[str, str]:
        card = card or self.card()
        res = self.say_yes(card)
        self.assertEqual(res.status_code, 202, res.text)
        return card, res.json()["run_id"]

    def letter(self, card: str) -> dict:
        return self.row("outbox", approval_id=card)

    def delivery(self, card: str) -> dict:
        [shown] = [a for a in self.call("GET", "/approvals").json() if a["id"] == card]
        return shown["delivery"]

    def cap(self, n: int) -> None:
        self.db.execute("update mailbox set daily_cap = %s where user_id = %s", [n, self.me])

    def next_worker(self) -> list[dict]:
        """The last one is gone: its lease runs out and another takes over."""
        self.db.execute(
            "update job set lease_until = now() - interval '1 second' "
            "where user_id = %s and status = 'leased'", [self.me]
        )
        self.hurry()
        return self.drain()

    def assert_sent(self, card: str, run: str) -> None:
        self.assertEqual(self.letter(card)["status"], "sent")
        self.assertEqual(self.row("approval", id=card)["status"], "executed")
        self.assertEqual(self.run_of(run)["status"], "completed")


class SendTest(GmailTest):
    def setUp(self):
        super().setUp()
        self.connect()

    def test_an_approved_reply_goes_out_from_their_address(self):
        card, run = self.approve(self.card(body="Hello Dana — é"))
        self.assertEqual(self.google.sent, [])
        self.drain()
        [email] = self.google.sent
        self.assertEqual(email["From"], f"Sam Rivers <{ADDRESS}>")
        self.assertEqual((email["To"], email["Subject"]), (CLIENT, "Your message to Sam Rivers"))
        letter = self.letter(card)
        text = email.get_content()
        self.assertTrue(text.startswith("Hello Dana — é"))
        self.assertIn(f"https://app.example/stop/{self.me}/{letter['id']}", text)
        self.assert_sent(card, run)
        self.assertEqual(
            (letter["delivered_via"], letter["sent_from"], letter["gmail_message_id"]),
            ("gmail", ADDRESS, self.google.messages[0]["id"]),
        )
        # The conversation keeps what was approved, not the line added to it.
        self.assertEqual(self.row("message", thread_id=self.thread)["body"], "Hello Dana — é")
        self.assertIn(CLIENT, self.steps(run)[-1]["rationale"])

    def test_the_card_says_what_will_happen_and_that_is_what_happens(self):
        card = self.card("send_quote", quote_id=self.quote(self.me, self.deal), deal_id=self.deal)
        shown = self.delivery(card)
        self.assertEqual(
            (shown["transport"], shown["to_email"], shown["sent_from"], shown["subject"]),
            ("gmail", CLIENT, ADDRESS, "Quote from Sam Rivers"),
        )
        self.approve(card)
        # Changed after the click: the letter goes where the card said.
        self.db.execute("update thread set contact_email = 'x@y.example' where id = %s", [self.thread])
        self.drain()
        [email] = self.google.sent
        self.assertEqual((email["To"], email["Subject"]), (shown["to_email"], shown["subject"]))

    def test_an_answer_joins_the_thread_and_names_the_newest_message(self):
        first, _ = self.approve()
        self.drain()
        self.google.receive(self.letter(first)["gmail_thread_id"], "<theirs@client.example>")
        second = self.card(body="And another thing")
        self.assertEqual(self.delivery(second)["subject"], "Re: Your message to Sam Rivers")
        self.approve(second)
        self.drain()
        email = self.google.sent[-1]
        self.assertEqual(email["In-Reply-To"], "<theirs@client.example>")
        self.assertEqual(email["References"], "<theirs@client.example>")
        self.assertEqual(self.letter(second)["gmail_thread_id"], self.letter(first)["gmail_thread_id"])

    def test_a_reminder_joins_its_own_invoice_and_not_another(self):
        def invoice(number: str) -> tuple[str, str]:
            row = self.invoice(self.me, self.deal, number=number)
            card = self.card("send_invoice", invoice_id=row, deal_id=self.deal)
            self.db.execute(
                "update approval set state_diff = jsonb_build_object('invoice', %s::text) where id = %s",
                [number, card],
            )
            self.approve(card)
            self.drain()
            return row, self.letter(card)["gmail_thread_id"]

        first, first_thread = invoice("INV-1")
        _, second_thread = invoice("INV-2")
        self.assertNotEqual(first_thread, second_thread)
        chase = self.card("send_payment_chase", invoice_id=first)
        self.db.execute(
            "update approval set state_diff = '{\"invoice\": \"INV-1\"}' where id = %s", [chase]
        )
        self.approve(chase)
        self.drain()
        self.assertEqual(self.google.sent[-1]["Subject"], "Re: Invoice INV-1 from Sam Rivers")
        self.assertEqual(self.letter(chase)["gmail_thread_id"], first_thread)

    def test_a_thread_deleted_in_gmail_starts_another(self):
        self.approve()
        self.drain()
        self.google.messages.clear()
        card, run = self.approve(self.card(body="Again"))
        self.drain()
        self.assert_sent(card, run)
        self.assertIsNone(self.google.sent[-1]["In-Reply-To"])

    def test_another_mailbox_does_not_use_the_first_ones_threads(self):
        self.approve()
        self.drain()
        self.google.address = "new@studio.example"
        self.connect()
        self.approve(self.card(body="Again"))
        self.drain()
        self.assertEqual(self.google.sent[-1]["Subject"], "Your message to Sam Rivers")
        self.assertEqual(self.google.count("GET /threads/{id}"), 0)


class StubTest(GmailTest):
    """Whatever Clockwork can't send, the freelancer sends, and the card says so."""

    def recorded(self, why: str) -> None:
        card = self.card()
        shown = self.delivery(card)
        self.assertEqual((shown["transport"], shown["blocked"]), ("stub", None))
        self.assertIn(why, shown["why_not"])
        self.approve(card)
        self.drain()
        self.assertEqual(self.letter(card)["delivered_via"], "stub")
        self.assertEqual(self.google.calls, [])

    def test_without_gmail(self):
        self.recorded("isn't connected")

    def test_without_an_address(self):
        self.connect()
        self.db.execute("update thread set contact_email = null where id = %s", [self.thread])
        self.recorded("no email address")

    def test_an_address_that_is_more_than_one_address(self):
        """It came from a public form."""
        self.connect()
        for raw in ("a@b.example, c@d.example", "a@b.example\nBcc: c@d.example", "Dana <a@b.example>",
                    "a@b.example;c@d.example", "nobody"):
            with self.subTest(raw=raw):
                self.db.execute(
                    "update thread set contact_email = %s where id = %s", [raw, self.thread]
                )
                self.recorded("one plain email address")

    def test_the_address_can_be_filled_in(self):
        self.connect()
        path = f"/threads/{self.thread}"
        bad = self.call("PATCH", path, json={"contact_email": "a@b.example, c@d.example"})
        self.assertEqual(bad.status_code, 422)
        res = self.call("PATCH", path, json={"contact_email": " new@client.example "})
        self.assertEqual(res.json()["contact_email"], "new@client.example")
        self.assertEqual(self.delivery(self.card())["to_email"], "new@client.example")

    def test_what_was_approved_for_gmail_is_never_just_recorded(self):
        self.connect()
        card, run = self.approve()
        self.call("DELETE", "/mailbox")
        [report] = self.drain()
        self.assertEqual(report["status"], "dead")
        self.assertEqual(self.letter(card)["status"], "failed")
        self.assertIn("disconnected", self.run_of(run)["error"])
        # Connected again, a retry sends it.
        self.connect()
        self.post(f"/jobs/{report['job_id']}/retry")
        self.drain()
        self.assert_sent(card, run)


class OnceTest(GmailTest):
    """However a worker ends, the client gets one email."""

    def setUp(self):
        super().setUp()
        self.connect()

    def test_dying_around_any_call_or_write(self):
        around_calls = [
            (when, call)
            for call in ("POST /token", "POST /drafts", SEND)
            for when in ("before", "after")
        ]
        for when, call in around_calls:
            with self.subTest(when=when, call=call):
                self.dies_then_recovers(lambda: self.google.next.update({call: (when, Died())}))
        for name in ("begin_sending", "set_draft", "mark_sent"):
            with self.subTest(write=name):
                self.dies_then_recovers(patch=name)

    def dies_then_recovers(self, plan=None, patch=None) -> None:
        before = len(self.google.sent)
        card, run = self.approve()
        if plan:
            plan()
        with self.assertRaises(Died):
            if patch:
                with patch_outbox(patch):
                    self.drain()
            else:
                self.drain()
        self.next_worker()
        self.assertEqual(len(self.google.sent) - before, 1)
        self.assert_sent(card, run)

    def test_no_answer_to_a_send_that_worked(self):
        card, run = self.approve()
        self.google.next[SEND] = ("after", httpx.ReadTimeout("slow"))
        [report] = self.drain()
        self.assertEqual(report["status"], "queued")
        self.hurry()
        self.drain()
        self.assertEqual(len(self.google.sent), 1)
        self.assert_sent(card, run)
        self.assertEqual(self.letter(card)["gmail_message_id"], self.google.messages[0]["id"])

    def test_no_answer_to_a_send_that_did_not(self):
        card, run = self.approve()
        self.google.next[SEND] = ("before", httpx.ConnectTimeout("slow"))
        self.drain()
        self.hurry()
        self.drain()
        self.assertEqual((len(self.google.sent), self.google.count("POST /drafts")), (1, 1))
        self.assert_sent(card, run)

    def test_a_draft_deleted_by_hand_asks_the_person(self):
        card, run = self.approve()
        self.google.next[SEND] = ("before", Died())
        with self.assertRaises(Died):
            self.drain()
        self.google.drafts.clear()
        [report] = self.next_worker()
        self.assertEqual((report["status"], self.google.sent), ("dead", []))
        self.assertIn("Look in your Sent folder", self.run_of(run)["error"])
        self.post(f"/jobs/{report['job_id']}/retry")
        self.drain()
        self.assertEqual(len(self.google.sent), 1)
        self.assert_sent(card, run)

    def test_a_draft_in_a_mailbox_no_longer_connected_is_not_sent_from_another(self):
        """Whether it went out can only be seen in the first mailbox."""
        card, run = self.approve()
        self.google.next[SEND] = ("after", Died())
        with self.assertRaises(Died):
            self.drain()
        self.google.address = "new@studio.example"
        self.connect()
        [report] = self.next_worker()
        self.assertEqual((report["status"], len(self.google.sent)), ("dead", 1))
        self.assertIn(f"Reconnect {ADDRESS}", self.run_of(run)["error"])
        self.google.address = ADDRESS
        self.connect()
        self.post(f"/jobs/{report['job_id']}/retry")
        self.drain()
        self.assertEqual(len(self.google.sent), 1)
        self.assert_sent(card, run)

    def test_a_worker_whose_lease_went_to_another_does_not_send(self):
        self.approve()
        real = gmail.Gmail.create_draft

        def slow(box, *a, **kw):
            made = real(box, *a, **kw)
            self.db.execute(
                "update job set attempts = attempts + 1 where user_id = %s", [self.me]
            )
            return made

        with patch.object(gmail.Gmail, "create_draft", slow):
            [report] = self.drain()
        self.assertEqual((report["status"], self.google.sent), ("lost", []))

    def test_a_reminder_for_an_invoice_paid_after_the_draft_was_saved(self):
        for went_out in (False, True):
            with self.subTest(went_out=went_out):
                self.google.messages.clear()
                invoice = self.invoice(self.me, self.deal, status="sent", number=f"INV-{went_out}")
                card, _ = self.approve(self.card("send_payment_chase", invoice_id=invoice))
                self.google.next[SEND] = ("after" if went_out else "before", Died())
                with self.assertRaises(Died):
                    self.drain()
                self.post(f"/invoices/{invoice}/paid")
                self.next_worker()
                self.assertEqual(self.letter(card)["status"], "sent" if went_out else "withdrawn")
                self.assertEqual((len(self.google.sent), self.google.drafts), (int(went_out), {}))


def patch_outbox(name: str):
    return patch.object(outbox, name, side_effect=Died())


class TroubleTest(GmailTest):
    def setUp(self):
        super().setUp()
        self.connect()

    def test_a_grant_google_no_longer_takes_asks_to_reconnect(self):
        card, run = self.approve()
        self.google.next["POST /token"] = httpx.Response(400, json={"error": "invalid_grant"})
        [report] = self.drain()
        self.assertEqual(report["status"], "dead")
        self.assertIn("Reconnect it in Settings", self.run_of(run)["error"])
        self.assertEqual(self.call("GET", "/mailbox").json()["mailbox"]["status"], "lapsed")
        # Nothing more is approved into a mailbox that cannot send.
        waiting = self.card()
        self.assertIn("reconnecting", self.delivery(waiting)["blocked"])
        res = self.post(f"/approvals/{waiting}/approve")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(self.row("approval", id=waiting)["status"], "pending")
        self.connect()
        self.post(f"/jobs/{report['job_id']}/retry")
        self.drain()
        self.assert_sent(card, run)

    def test_our_own_bad_credentials_do_not_blame_their_grant(self):
        self.approve()
        self.google.next["POST /token"] = httpx.Response(401, json={"error": "invalid_client"})
        [report] = self.drain()
        self.assertEqual(report["status"], "dead")
        self.assertEqual(self.row("mailbox", user_id=self.me)["status"], "connected")

    def test_a_reconnect_is_not_undone_by_an_attempt_with_the_old_token(self):
        old = self.row("mailbox", user_id=self.me)["refresh_token"]
        self.connect()
        with as_user(self.me), connection() as conn:
            mailboxes.mark_lapsed(conn, user_id=self.me, refresh_token=old)
        self.assertEqual(self.row("mailbox", user_id=self.me)["status"], "connected")

    def test_gmail_saying_slow_down_costs_no_attempt(self):
        for answer in (
            refusal(429, "rateLimitExceeded", "Too many requests", **{"retry-after": "1800"}),
            refusal(403, "userRateLimitExceeded"),
        ):
            with self.subTest(status=answer.status_code):
                card, run = self.approve()
                left = self.db.execute(
                    "select max_attempts - attempts as n from job where status = 'queued' and user_id = %s",
                    [self.me],
                ).fetchone()["n"]
                self.google.next[SEND] = answer
                [report] = self.drain()
                self.assertEqual(report["status"], "queued")
                self.assertGreaterEqual(
                    report["retry_in_seconds"], 1800 if answer.status_code == 429 else 60
                )
                job = self.row("job", id=report["job_id"])
                self.assertEqual(job["max_attempts"] - job["attempts"], left)
                self.assertIn("slow down", self.steps(run)[-1]["rationale"])
                self.hurry()
                self.drain()
                self.assert_sent(card, run)

    def test_a_refusal_that_would_repeat_is_not_repeated(self):
        card, run = self.approve()
        self.google.next["POST /drafts"] = refusal(400, "invalidArgument", "Invalid To header")
        [report] = self.drain()
        self.assertEqual((report["status"], self.letter(card)["status"]), ("dead", "failed"))
        self.assertIn("Invalid To header", self.run_of(run)["error"])

    def test_no_token_reaches_the_trace(self):
        _, run = self.approve()
        self.google.next["POST /drafts"] = ("before", httpx.ConnectError("refused"))
        self.drain()
        kept = str(self.steps(run)) + str(self.rows("job", user_id=self.me))
        for secret in ("refresh", "access_token", "Bearer", "client-secret"):
            self.assertNotIn(secret, kept)


class CapTest(GmailTest):
    def setUp(self):
        super().setUp()
        self.connect()

    def test_past_the_cap_a_letter_waits_and_then_goes(self):
        self.cap(2)
        for _ in range(2):
            self.approve()
        self.drain()
        card, run = self.approve()
        [report] = self.drain()
        self.assertEqual((report["status"], len(self.google.sent)), ("queued", 2))
        self.assertAlmostEqual(report["retry_in_seconds"], 24 * 3600, delta=60)
        self.assertIn("the daily limit of 2", self.steps(run)[-1]["rationale"])
        self.assertEqual(self.run_of(run)["status"], "running")
        self.assertEqual(self.call("GET", "/mailbox").json()["mailbox"]["sent_today"], 2)
        self.db.execute(
            "update outbox set sending_at = sending_at - interval '25 hours' where user_id = %s",
            [self.me],
        )
        self.hurry()
        self.drain()
        self.assert_sent(card, run)

    def test_waiting_for_room_never_uses_up_the_attempts(self):
        self.cap(1)
        self.approve()
        self.drain()
        self.approve()
        for _ in range(8):  # more than a job's five attempts
            self.hurry()
            [report] = self.drain()
            self.assertEqual(report["status"], "queued")
        self.db.execute("update job set created_at = now() - interval '5 days' where user_id = %s", [self.me])
        self.hurry()
        self.assertEqual(self.drain()[0]["status"], "queued")

    def test_two_workers_cannot_both_send_the_last_one(self):
        self.cap(1)
        for _ in range(4):
            self.approve()
        real = mailboxes.seconds_until_room

        def looks_then_dawdles(*a, **kw):
            found = real(*a, **kw)
            time.sleep(0.1)
            return found

        with patch.object(mailboxes, "seconds_until_room", looks_then_dawdles):
            self.at_once(*[lambda: worker.drain(600, user_id=self.me)] * 4)
        self.assertEqual(len(self.google.sent), 1)

    def test_a_letter_does_not_wait_for_itself(self):
        self.cap(1)
        card, run = self.approve()
        self.google.next[SEND] = ("before", httpx.ConnectError("down"))
        self.drain()
        self.hurry()
        self.drain()
        self.assert_sent(card, run)

    def test_a_letter_retried_after_failing_counts_while_it_is_sending(self):
        self.cap(1)
        failed, _ = self.approve()
        with patch("clockwork.delivery._transmit", side_effect=ValueError("no")):
            [report] = self.drain()
        self.assertEqual(self.letter(failed)["status"], "failed")
        self.approve()
        self.db.execute("update job set run_after = now() + interval '1 hour' "
                        "where user_id = %s and status = 'queued'", [self.me])
        self.post(f"/jobs/{report['job_id']}/retry")
        real = mailbox.open_mailbox

        def while_it_is_sending(*a):
            """Another worker takes the second letter now."""
            with patch.object(mailbox, "open_mailbox", real):
                self.hurry()
                self.drain()
            return real(*a)

        with patch.object(mailbox, "open_mailbox", while_it_is_sending):
            self.drain()
        self.assertEqual(len(self.google.sent), 1)


class OptOutTest(GmailTest):
    def setUp(self):
        super().setUp()
        self.connect()

    def public(self, method: str, letter: str, user: str | None = None):
        return self.http.request(method, f"/stop/{user or self.me}/{letter}")

    def test_the_link_stops_every_later_letter(self):
        first, _ = self.approve()
        self.drain()
        letter = str(self.letter(first)["id"])
        shown = self.public("GET", letter).json()
        self.assertEqual(shown, {"name": "Sam Rivers", "email": CLIENT, "stopped": False})
        # Opening it is not enough: mail scanners open every link.
        self.assertEqual(self.rows("suppression", user_id=self.me), [])

        approved_before, run = self.approve()
        self.assertEqual(self.public("POST", letter).status_code, 200)
        self.assertEqual(self.public("POST", letter).status_code, 200)
        self.assertEqual(self.row("suppression", user_id=self.me)["reason"], "opt_out")
        self.assertTrue(self.public("GET", letter).json()["stopped"])

        self.drain()
        self.assertEqual(len(self.google.sent), 1)
        self.assertIn("asked not to get email", self.run_of(run)["error"])
        self.assertEqual(self.letter(approved_before)["status"], "failed")
        card = self.card()
        self.assertIn("asked not to get email", self.delivery(card)["blocked"])
        res = self.post(f"/approvals/{card}/approve")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(len(self.rows("message", thread_id=self.thread)), 2)

    def test_the_link_is_no_use_without_the_letter(self):
        first, _ = self.approve()
        letter = str(self.letter(first)["id"])
        for user, wrong in ((self.other, letter), (self.me, self.thread), (self.me, "x")):
            for method in ("GET", "POST"):
                self.assertEqual(self.public(method, wrong, user).status_code, 404)
        self.assertEqual(self.rows("suppression", user_id=self.me), [])

    def test_the_list_is_kept_by_hand_too_and_ignores_case(self):
        self.post("/suppressions", json={"email": CLIENT.upper()})
        self.assertIsNotNone(self.delivery(self.card())["blocked"])
        [entry] = self.call("GET", "/suppressions").json()
        self.assertEqual((entry["email"], entry["reason"]), (CLIENT, "manual"))
        self.assertEqual(self.call("DELETE", f"/suppressions/{entry['id']}").status_code, 200)
        self.assertIsNone(self.delivery(self.card())["blocked"])
        self.assertEqual(self.post("/suppressions", json={"email": "nope"}).status_code, 422)

    def test_another_workspaces_list_does_not_count(self):
        self.post("/suppressions", json={"email": CLIENT}, user=self.other)
        self.assertIsNone(self.delivery(self.card())["blocked"])


class ConnectTest(GmailTest):
    def begin(self, user: str | None = None) -> dict:
        res = self.post("/mailbox/connect", user=user)
        self.assertEqual(res.status_code, 200, res.text)
        return {k: v[0] for k, v in parse_qs(urlsplit(res.json()["url"]).query).items()}

    def finish(self, state: str, user: str | None = None):
        return self.post("/mailbox/callback", json={"code": "c", "state": state}, user=user)

    def test_connecting(self):
        asked = self.begin()
        self.assertEqual(asked["redirect_uri"], "https://app.example/auth/gmail/callback")
        self.assertEqual(
            (asked["access_type"], asked["prompt"], asked["code_challenge_method"]),
            ("offline", "consent", "S256"),
        )
        res = self.finish(asked["state"])
        self.assertEqual(res.status_code, 200, res.text)
        shown = res.json()["mailbox"]
        self.assertEqual((shown["email"], shown["status"], shown["sent_today"]), (ADDRESS, "connected", 0))
        self.assertNotIn("refresh_token", res.text)
        exchanged = self.google.forms[0]
        self.assertEqual(
            gmail.consent_url(state="s", verifier=exchanged["code_verifier"], redirect_uri="r")
            .split("code_challenge=")[1].split("&")[0],
            asked["code_challenge"],
        )
        kept = self.row("mailbox", user_id=self.me)["refresh_token"]
        self.assertNotIn("refresh", kept)
        self.approve()
        self.drain()
        self.assertEqual(len(self.google.sent), 1)

    def test_a_state_from_another_workspace_or_from_long_ago_is_refused(self):
        theirs = self.begin(self.other)["state"]
        self.assertEqual(self.finish(theirs).status_code, 400)
        mine = self.begin()["state"]
        with patch.object(mailbox, "STATE_SECONDS", -1):
            self.assertEqual(self.finish(mine).status_code, 400)
        self.assertEqual(self.finish("made up").status_code, 400)
        self.assertEqual(self.google.calls, [])
        self.assertEqual(self.rows("mailbox", user_id=self.me), [])

    def test_a_sealed_token_is_not_a_state(self):
        """Both are sealed with one key, so each says what it is for."""
        self.connect()
        self.assertEqual(
            self.finish(self.row("mailbox", user_id=self.me)["refresh_token"]).status_code, 400
        )
        with self.assertRaises(gmail.Lapsed):
            mailbox.open_mailbox(self.me, self.begin()["state"])

    def test_an_unticked_permission_is_not_a_connection(self):
        self.google.scope = gmail.SCOPES[1]
        res = self.finish(self.begin()["state"])
        self.assertEqual(res.status_code, 403)
        self.assertIn("allow both", res.json()["detail"])
        self.assertEqual(self.rows("mailbox", user_id=self.me), [])
        self.assertEqual(self.google.revoked, ["refresh"])

    def test_the_demo_cannot_connect_one(self):
        headers = tokens.bearer(self.me, anonymous=True)
        res = self.http.post("/mailbox/connect", headers=headers)
        self.assertEqual(res.status_code, 403, res.text)

    def test_a_deployment_without_the_settings_offers_nothing(self):
        with patch.object(settings, "token_key", None):
            self.assertFalse(self.call("GET", "/mailbox").json()["available"])
            self.assertEqual(self.post("/mailbox/connect").status_code, 503)

    def test_a_token_copied_to_another_workspace_does_not_open(self):
        self.connect()
        sealed = self.row("mailbox", user_id=self.me)["refresh_token"]
        with self.assertRaises(gmail.Lapsed):
            mailbox.open_mailbox(self.other, sealed)
        mailbox.open_mailbox(self.me, sealed)

    def test_the_key_can_be_rotated(self):
        self.connect()
        sealed = self.row("mailbox", user_id=self.me)["refresh_token"]
        new = Fernet.generate_key().decode()
        with patch.object(settings, "token_key", f"{new}, {settings.token_key}"):
            mailbox.open_mailbox(self.me, sealed)
        with patch.object(settings, "token_key", new), self.assertRaises(gmail.Lapsed):
            mailbox.open_mailbox(self.me, sealed)

    def test_disconnecting_forgets_the_token_even_if_google_is_down(self):
        self.connect()
        self.google.next["POST /revoke"] = ("before", httpx.ConnectError("down"))
        self.assertIsNone(self.call("DELETE", "/mailbox").json()["mailbox"])
        self.connect()
        self.call("DELETE", "/mailbox")
        self.assertEqual(self.google.revoked, ["refresh"])

    def test_deleting_the_workspace_revokes_it(self):
        self.connect()
        self.assertEqual(self.call("DELETE", "/accounts/me").status_code, 200)
        self.assertEqual(self.google.revoked, ["refresh"])
