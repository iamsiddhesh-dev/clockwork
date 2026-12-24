"""The public intake form: what it lets in, and what a message costs."""

import asyncio
import logging
import unittest
from unittest.mock import patch

import httpx
from psycopg import OperationalError

from clockwork import intake, worker
from clockwork.config import settings
from clockwork.db import as_service, connection
from clockwork.llm.client import Reply
from clockwork.repo import llm as llm_repo
from clockwork.repo import runs as run_repo
from tests.integration.base import DatabaseTest
from tests.scripted import agent_model, asks_for, call, says

ENQUIRY = "We need a booking page with card payments for our studio."
ADVERT = "We offer cheap backlinks and guest posts for your website. Reply for prices."


def verdict(spam: bool, reason: str = "Because.") -> Reply:
    return asks_for(call("IntakeVerdict", {"spam": spam, "reason": reason}))


class Sorter:
    """In place of the model that is asked whether a message is spam."""

    def __init__(self, *replies: Reply):
        self.replies = list(replies)
        self.requests: list[list[dict]] = []

    def complete(self, messages, *, tools=None, tool_choice=None) -> Reply:
        self.requests.append(messages)
        return self.replies.pop(0)


class IntakeTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam")

    def send(self, message: str = ENQUIRY, **fields) -> httpx.Response:
        return self.http.post(
            f"/intake/{self.me}", json={"contact_name": "Dana", "message": message, **fields}
        )

    def only_a_day_of(self, limits: dict, allowed: int):
        """A minute's allowance refills while a slow test runs; a day's of a
        few requests does not, so counts can be exact."""
        return patch.dict(limits, {"requests_minute": 1_000, "requests_day": allowed})

    def from_address(self, ip: str):
        return patch("clockwork.intake.client_ip", return_value=ip)

    def saved(self) -> int:
        return len(self.rows("thread", user_id=self.me))

    def sorted_by(self, sorter: Sorter, agent=(says("Read it."),)):
        """Run the queued jobs, with these standing in for the two models."""
        with patch("clockwork.ledger.get_model", return_value=sorter):
            with agent_model(*agent) as model:
                self.drain()
        return model


class LimitTest(IntakeTest):
    def test_a_burst_from_one_address_is_refused(self):
        with self.only_a_day_of(intake.PER_SENDER, 3):
            answers = [self.send(f"{ENQUIRY} {n}") for n in range(8)]
        self.assertEqual([a.status_code for a in answers], [202] * 3 + [429] * 5)
        self.assertGreater(int(answers[-1].headers["Retry-After"]), 0)
        self.assertEqual(self.saved(), 3)
        self.assertEqual(len(self.rows("job", user_id=self.me)), 3)

    def test_a_flood_from_one_address_leaves_the_others_their_turn(self):
        for n in range(30):
            self.send(f"{ENQUIRY} {n}")
        with self.from_address("203.0.113.9"):
            self.assertEqual(self.send().status_code, 202)

    def test_a_workspace_takes_only_so_many_from_everyone(self):
        answers = []
        with self.only_a_day_of(intake.PER_WORKSPACE, 10):
            for n in range(14):
                with self.from_address(f"203.0.113.{n}"):
                    answers.append(self.send(f"{ENQUIRY} {n}").status_code)
        self.assertEqual(answers, [202] * 10 + [429] * 4)
        self.assertEqual(self.saved(), 10)

    def test_the_addresses_themselves_are_not_stored(self):
        with self.from_address("203.0.113.9"):
            self.send()
        names = [r["budget"] for r in self.db.execute("select budget from llm_budget").fetchall()]
        self.assertFalse([n for n in names if "203.0.113.9" in n])
        self.assertIn(intake.sender_key("203.0.113.9"), names)

    def test_an_allowance_idle_for_a_day_is_forgotten_and_others_are_kept(self):
        self.send()
        with as_service(), connection() as conn:
            llm_repo.forget_idle(conn, prefix=intake.PREFIX)
        kept = "select count(*) as n from llm_budget where budget like 'intake/%'"
        self.assertEqual(self.db.execute(kept).fetchone()["n"], 2)
        self.db.execute("update llm_bucket set refilled_at = now() - interval '25 hours'")
        self.db.execute("insert into llm_budget (budget) values ('a-model') on conflict do nothing")
        self.addCleanup(self.db.execute, "delete from llm_budget where budget = 'a-model'")
        with as_service(), connection() as conn:
            llm_repo.forget_idle(conn, prefix=intake.PREFIX)
        self.assertEqual(self.db.execute(kept).fetchone()["n"], 0)
        self.assertEqual(
            len(self.db.execute("select 1 from llm_budget where budget = 'a-model'").fetchall()), 1
        )

    def test_a_body_too_large_to_be_a_message_is_refused(self):
        res = self.send("x" * 100_000)
        self.assertEqual(res.status_code, 413, res.text)
        self.assertEqual(self.saved(), 0)

    def test_so_is_one_that_does_not_say_how_long_it_is(self):
        def pieces():
            yield b'{"message": "'
            for _ in range(100):
                yield b"x" * 1_000
            yield b'"}'

        res = self.http.post(
            f"/intake/{self.me}", content=pieces(), headers={"Content-Type": "application/json"}
        )
        self.assertEqual(res.status_code, 413, res.text)
        self.assertEqual(self.saved(), 0)

    def test_fields_longer_than_the_form_allows_are_refused(self):
        self.assertEqual(self.send("x" * 5_001).status_code, 422)
        self.assertEqual(self.send(contact_name="x" * 101).status_code, 422)
        self.assertEqual(self.send("").status_code, 422)
        self.assertEqual(self.saved(), 0)

    def test_a_message_of_the_longest_length_gets_through(self):
        self.assertEqual(self.send("é" * 5_000).status_code, 202)

    def test_the_page_on_another_origin_can_read_a_refusal(self):
        res = self.http.post(
            f"/intake/{self.me}", json={"message": "x" * 100_000},
            headers={"Origin": "http://localhost:3000"},
        )
        self.assertEqual(res.headers.get("access-control-allow-origin"), "http://localhost:3000")


class BodyInPiecesTest(unittest.TestCase):
    """The test client hands a body over whole; a real server need not."""

    def post(self, *pieces: bytes) -> tuple[int | None, bytes]:
        """Through the size limit: the status it answered itself, if it did,
        and what the app behind it was given."""
        queue = [
            {"type": "http.request", "body": piece, "more_body": n < len(pieces) - 1}
            for n, piece in enumerate(pieces)
        ]
        given, sent = bytearray(), []

        async def app(scope, receive, send):
            while True:
                message = await receive()
                given.extend(message["body"])
                if not message["more_body"]:
                    return

        async def receive():
            return queue.pop(0)

        async def send(message):
            sent.append(message)

        scope = {"type": "http", "path": "/intake/x"}
        asyncio.run(intake.BodyLimit(app, max_bytes=10)(scope, receive, send))
        return (sent[0]["status"] if sent else None), bytes(given)

    def test_pieces_are_counted_together(self):
        self.assertEqual(self.post(b"123456", b"789012"), (413, b""))

    def test_pieces_within_the_limit_all_arrive(self):
        self.assertEqual(self.post(b"1234", b"5678", b"90"), (None, b"1234567890"))


class TurnstileTest(IntakeTest):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(settings, "turnstile_site_key", "site"))
        self.enterContext(patch.object(settings, "turnstile_secret_key", "secret"))

    def cloudflare(self, answer=None, *, error: Exception | None = None):
        request = httpx.Request("POST", intake.SITEVERIFY)
        response = httpx.Response(200, json=answer or {"success": True}, request=request)
        return patch("clockwork.intake.httpx.post", side_effect=error, return_value=response)

    def test_the_form_is_told_the_site_key(self):
        self.assertEqual(
            self.http.get(f"/intake/{self.me}").json()["turnstile_site_key"], "site"
        )

    def test_a_message_without_a_token_is_refused_without_asking(self):
        with self.cloudflare() as post:
            self.assertEqual(self.send().status_code, 403)
        post.assert_not_called()
        self.assertEqual(self.saved(), 0)

    def test_a_token_cloudflare_refuses_saves_nothing(self):
        with self.cloudflare({"success": False, "error-codes": ["timeout-or-duplicate"]}):
            self.assertEqual(self.send(turnstile_token="used").status_code, 403)
        self.assertEqual(self.saved(), 0)

    def test_a_good_token_gets_through_and_is_checked_with_the_secret(self):
        with self.cloudflare() as post:
            self.assertEqual(self.send(turnstile_token="good").status_code, 202)
        sent = post.call_args.kwargs["data"]
        self.assertEqual((sent["secret"], sent["response"]), ("secret", "good"))

    def test_when_cloudflare_cannot_be_asked_the_sender_is_told_to_retry(self):
        with self.cloudflare(error=httpx.ConnectTimeout("no answer")):
            self.assertEqual(self.send(turnstile_token="good").status_code, 503)
        self.assertEqual(self.saved(), 0)

    def test_what_fails_the_check_does_not_use_up_the_workspaces_allowance(self):
        with self.cloudflare({"success": False}):
            for n in range(15):
                with self.from_address(f"203.0.113.{n}"):
                    self.assertEqual(self.send(turnstile_token="bot").status_code, 403)
        with self.cloudflare(), self.from_address("198.51.100.1"):
            self.assertEqual(self.send(turnstile_token="good").status_code, 202)


class TriageTest(IntakeTest):
    def spam_of(self, thread_id: str) -> str | None:
        return self.row("thread", id=thread_id)["spam_reason"]

    def test_the_sender_is_answered_before_anything_is_sorted(self):
        with patch("clockwork.ledger.get_model", side_effect=AssertionError("asked")):
            body = self.send().json()
        self.assertEqual(set(body), {"thread_id", "run_id"})
        job = self.row("job", user_id=self.me)
        self.assertEqual((job["kind"], job["priority"]), ("intake_message", 100))
        run = self.row("agent_run", id=body["run_id"])
        self.assertEqual(str(run["limited_to_thread"]), body["thread_id"])

    def test_spam_costs_one_model_call_and_is_held(self):
        body = self.send(ADVERT).json()
        sorter = Sorter(verdict(True, "Selling search ranking."))
        agent = self.sorted_by(sorter)
        self.assertEqual(len(sorter.requests), 1)
        self.assertEqual(agent.requests, [])
        self.assertEqual(self.spam_of(body["thread_id"]), "Selling search ranking.")
        self.assertEqual(self.rows("deal", user_id=self.me), [])
        self.assertEqual(self.rows("approval", user_id=self.me), [])
        run = self.row("agent_run", id=body["run_id"])
        self.assertEqual(run["status"], "completed")
        self.assertIn("Selling search ranking.", run["outcome"])
        self.assertEqual(self.row("token_ledger", user_id=self.me)["requests"], 1)

    def test_a_reason_is_shown_as_a_sentence(self):
        thread = self.send(ADVERT).json()["thread_id"]
        self.sorted_by(Sorter(verdict(True, "Selling search ranking")))
        self.assertEqual(self.spam_of(thread), "Selling search ranking.")

    def test_a_real_enquiry_becomes_a_deal_and_reaches_the_agent(self):
        body = self.send().json()
        sorter = Sorter(verdict(False))
        agent = self.sorted_by(sorter)
        self.assertEqual(len(sorter.requests), 1)
        self.assertEqual(len(agent.requests), 1)
        deal = self.row("deal", user_id=self.me)
        self.assertIn(str(deal["id"]), agent.requests[0]["messages"][-1]["content"])
        offered = [tool["function"]["name"] for tool in agent.requests[0]["tools"]]
        self.assertNotIn("log_message", offered)
        self.assertIsNone(self.spam_of(body["thread_id"]))
        self.assertEqual(self.row("agent_run", id=body["run_id"])["status"], "completed")

    def test_a_strangers_words_are_kept_from_models_that_train_on_them(self):
        body = self.send().json()
        self.sorted_by(Sorter(verdict(False)))
        self.assertTrue(self.row("agent_run", id=body["run_id"])["read_email"])

    def test_the_sorter_is_given_the_name_and_words_but_not_the_address(self):
        self.send(contact_email="dana@client.example")
        sorter = Sorter(verdict(True))
        self.sorted_by(sorter)
        asked = str(sorter.requests[0])
        self.assertIn(ENQUIRY, asked)
        self.assertNotIn("dana@client.example", asked)

    def test_what_the_rules_can_tell_costs_no_model_call(self):
        links = " ".join(f"https://spam.example/{n}" for n in range(5))
        cases = {
            "field that people cannot see": {"message": ENQUIRY, "referral_code": "x"},
            "link markup": {"message": 'See <a href="https://spam.example">this</a>'},
            "5 or more links": {"message": links},
        }
        with self.from_address("203.0.113.1"):
            threads = [self.send(**fields).json()["thread_id"] for fields in cases.values()]
        sorter = Sorter()
        agent = self.sorted_by(sorter)
        self.assertEqual((sorter.requests, agent.requests), ([], []))
        for thread, expected in zip(threads, cases):
            with self.subTest(expected):
                self.assertIn(expected, self.spam_of(thread))

    def test_the_same_words_again_cost_nothing(self):
        first = self.send(ADVERT).json()["thread_id"]
        again = self.send(ADVERT).json()["thread_id"]
        sorter = Sorter(verdict(False))
        self.sorted_by(sorter)
        self.assertEqual(len(sorter.requests), 1)
        self.assertIsNone(self.spam_of(first))
        self.assertIn("already sent", self.spam_of(again))

    def test_a_message_the_model_cannot_sort_is_treated_as_a_lead(self):
        body = self.send().json()
        sorter = Sorter(says("no idea"), says("still no idea"))
        with self.assertLogs("clockwork.intake", logging.WARNING):
            agent = self.sorted_by(sorter)
        self.assertEqual(len(agent.requests), 1)
        self.assertIsNone(self.spam_of(body["thread_id"]))

    def test_an_attempt_after_a_failure_does_not_sort_again(self):
        self.send()
        sorter = Sorter(verdict(False))
        with patch("clockwork.ledger.get_model", return_value=sorter):
            with agent_model(httpx.ConnectError("gone"), says("Read it.")):
                self.drain()
                self.db.execute("update job set run_after = now() where user_id = %s", [self.me])
                self.drain()
        self.assertEqual(len(sorter.requests), 1)
        self.assertEqual(self.row("job", user_id=self.me)["status"], "succeeded")
        self.assertEqual(len(self.rows("deal", user_id=self.me)), 1)

    def test_a_verdict_is_saved_with_what_it_changed(self):
        """Killed between the two, it would be sorted again, perhaps the other
        way, and answered while held as spam."""
        self.send(ADVERT)
        real = run_repo.log_event

        def lost(*a, **kw):
            if "triage" in kw["payload"]:
                raise OperationalError("connection lost")
            real(*a, **kw)

        with patch.object(run_repo, "log_event", lost):
            self.sorted_by(Sorter(verdict(True)))
        [thread] = self.rows("thread", user_id=self.me)
        self.assertIsNone(thread["spam_reason"])

    def test_a_held_message_can_be_answered_after_all(self):
        thread = self.send(ADVERT).json()["thread_id"]
        self.sorted_by(Sorter(verdict(True)))
        res = self.post(f"/threads/{thread}/not-spam")
        self.assertEqual(res.status_code, 202, res.text)
        self.assertIsNone(self.spam_of(thread))
        self.assertEqual(str(self.row("deal", user_id=self.me)["thread_id"]), thread)
        run = self.row("agent_run", id=res.json()["run_id"])
        self.assertEqual(str(run["limited_to_thread"]), thread)
        self.assertEqual(self.post(f"/threads/{thread}/not-spam").status_code, 409)
        self.assertEqual(len(self.rows("deal", user_id=self.me)), 1)
        with agent_model(says("Read it.")) as model:
            self.assertEqual([r["status"] for r in self.drain()], ["succeeded"])
        self.assertEqual(len(model.requests), 1)
        # Nothing sorted it this time, so the thread itself has to say whose
        # words these are.
        self.assertTrue(self.row("agent_run", id=res.json()["run_id"])["read_email"])

    def test_the_worker_counts_it_as_work_nobody_is_waiting_for(self):
        self.assertEqual(worker.KINDS["intake_message"].spends, "scheduled")


class AddressTest(IntakeTest):
    class Request:
        def __init__(self, headers: dict, peer: str):
            self.headers = headers
            self.client = type("Peer", (), {"host": peer})

    def test_a_header_is_only_believed_where_the_platform_writes_it(self):
        request = self.Request({"x-real-ip": "203.0.113.5"}, "10.0.0.1")
        with patch.dict("os.environ", {"VERCEL": ""}):
            self.assertEqual(intake.client_ip(request), "10.0.0.1")
        with patch.dict("os.environ", {"VERCEL": "1"}):
            self.assertEqual(intake.client_ip(request), "203.0.113.5")

    def test_one_network_is_one_sender(self):
        key = intake.sender_key
        self.assertEqual(key("2001:db8:1:2::1"), key("2001:db8:1:2:ffff::9"))
        self.assertNotEqual(key("2001:db8:1:2::1"), key("2001:db8:1:3::1"))
        self.assertEqual(key("::ffff:203.0.113.5"), key("203.0.113.5"))
        self.assertNotEqual(key("203.0.113.5"), key("203.0.113.6"))
