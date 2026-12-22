"""One allowance, many callers: nothing is spent twice, and an outage is
found once. Against real postgres, with the clock passed in where time
matters and real threads where it does not."""

import threading
import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from clockwork.llm import capacity
from clockwork.llm.client import Reply
from clockwork.llm.errors import ProviderError, ProvidersUnavailable
from clockwork.llm.providers import Budget, Candidate
from clockwork.llm.router import Router
from tests import LOCAL_DATABASE_URL
from tests.integration.base import DatabaseTest

START = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
HELLO = [{"role": "user", "content": "hello"}]


class CapacityTest(DatabaseTest):
    def setUp(self):
        self.name = f"test/{uuid4()}"
        self.addCleanup(self.db.execute, "delete from llm_budget where budget = %s", [self.name])
        self.limits: dict = {}
        self.zone = None
        self.now = START

    def later(self, **delta):
        self.now += timedelta(**delta)

    def reserve(self, tokens=0):
        return self.db.execute(
            "select * from llm_reserve(%s, %s, %s, %s, 95, %s)",
            [self.name, Jsonb(self.limits), self.zone, tokens, self.now],
        ).fetchone()

    def settle(self, *, requests=0, tokens=0, observed=None, block=0.0, failed=False, probe=False, trip=3):
        self.db.execute(
            "select llm_settle(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 30, %s)",
            [self.name, Jsonb(self.limits), self.zone, requests, tokens, Jsonb(observed or {}),
             block, failed, probe, trip, self.now],
        )

    def left(self, metric):
        row = self.db.execute(
            "select remaining from llm_bucket where budget = %s and metric = %s", [self.name, metric]
        ).fetchone()
        return row and round(row["remaining"], 3)

    def granted(self, count, **kw):
        return [self.reserve(**kw)["granted"] for _ in range(count)]


class TestBuckets(CapacityTest):
    def test_a_bucket_empties_and_refills_continuously(self):
        self.limits = {"requests_day": 100}
        self.assertEqual(self.granted(101), [True] * 100 + [False])
        self.assertAlmostEqual(self.reserve()["wait_seconds"], 864, delta=0.01)  # what groq says
        self.later(seconds=863)
        self.assertFalse(self.reserve()["granted"])
        self.later(seconds=2)
        self.assertEqual(self.granted(2), [True, False])

    def test_a_refusal_takes_nothing_from_the_other_buckets(self):
        self.limits = {"requests_minute": 10, "tokens_minute": 8000}
        self.reserve(tokens=7000)
        refused = self.reserve(tokens=2000)
        self.assertEqual(refused["reason"], "tokens_minute spent")
        self.assertAlmostEqual(refused["wait_seconds"], 7.5, delta=0.01)
        self.assertEqual(self.left("requests_minute"), 9)

    def test_what_was_not_used_is_given_back_and_never_more_than_the_limit(self):
        self.limits = {"tokens_minute": 8000}
        self.reserve(tokens=3000)
        self.settle(tokens=2000)
        self.assertEqual(self.left("tokens_minute"), 7000)
        self.settle(tokens=5000)
        self.assertEqual(self.left("tokens_minute"), 8000)

    def test_using_more_than_reserved_is_a_debt(self):
        self.limits = {"tokens_minute": 8000}
        self.reserve(tokens=8000)
        self.settle(tokens=-4000)
        self.assertAlmostEqual(self.reserve(tokens=1)["wait_seconds"], 30, delta=0.1)

    def test_a_request_over_the_limit_is_told_never(self):
        self.limits = {"tokens_minute": 8000}
        refused = self.reserve(tokens=8001)
        self.assertEqual((refused["granted"], refused["wait_seconds"]), (False, float("inf")))

    def test_a_day_that_ends_at_midnight_somewhere(self):
        self.limits, self.zone = {"requests_day": 2}, "America/Los_Angeles"
        self.assertEqual(self.granted(3), [True, True, False])
        self.assertEqual(self.reserve()["wait_seconds"], 20 * 3600)  # noon utc is 4 am there
        self.later(hours=19, minutes=59)
        self.assertFalse(self.reserve()["granted"])
        self.later(minutes=2)
        self.assertEqual(self.granted(3), [True, True, False])


class TestWhatTheProviderSays(CapacityTest):
    def test_it_lowers_our_count_and_never_raises_it(self):
        self.limits = {"requests_day": 100}
        self.reserve()
        self.settle(observed={"requests_day": {"capacity": 100, "remaining": 73}})
        self.assertEqual(self.left("requests_day"), 73)
        self.reserve()
        # A reply from before that second call: the provider has not seen it.
        self.settle(observed={"requests_day": {"capacity": 100, "remaining": 73}})
        self.assertEqual(self.left("requests_day"), 72)

    def test_a_limit_that_was_cut_applies_at_once(self):
        self.limits = {"requests_day": 1000}
        self.reserve()
        self.settle(observed={"requests_day": {"capacity": 100, "remaining": 1}})
        self.assertEqual(self.granted(2), [True, False])

    def test_a_limit_that_was_raised_does_too(self):
        self.limits = {"requests_day": 1}
        self.reserve()
        self.settle(observed={"requests_day": {"capacity": 1000, "remaining": 999}})
        self.assertTrue(self.reserve()["granted"])

    def test_an_unpublished_limit_is_learned_and_later_forgotten(self):
        self.limits, self.zone = {"requests_day": None}, "UTC"
        self.assertTrue(self.reserve()["granted"])
        self.assertIsNone(self.left("requests_day"))
        self.settle(observed={"requests_day": {"capacity": 5, "remaining": 0}}, block=38)
        self.later(minutes=1)  # past the short wait it gave
        self.assertEqual(self.reserve()["wait_seconds"], 12 * 3600 - 60)
        self.later(days=1)
        self.assertEqual(self.granted(6), [True] * 5 + [False])
        self.later(days=7)
        self.assertEqual(self.granted(6), [True] * 6)

    def test_a_refusal_pauses_it_for_everyone(self):
        self.reserve()
        self.settle(block=20)
        self.settle(block=5)  # a shorter one does not cut that short
        self.assertAlmostEqual(self.reserve()["wait_seconds"], 20, delta=0.01)
        self.later(seconds=21)
        self.assertTrue(self.reserve()["granted"])


class TestBreaker(CapacityTest):
    def fail(self, times=1, **kw):
        for _ in range(times):
            self.settle(failed=True, **kw)

    def setUp(self):
        super().setUp()
        self.reserve()

    def test_three_failures_in_a_row_open_it(self):
        self.fail(2)
        self.settle()  # an answer in between
        self.fail(2)
        self.assertTrue(self.reserve()["granted"])
        self.fail()
        refused = self.reserve()
        self.assertEqual((refused["reason"], refused["wait_seconds"]), ("breaker open", 30))

    def test_one_is_let_through_to_see(self):
        self.fail(3)
        self.later(seconds=31)
        first, second = self.reserve(), self.reserve()
        self.assertEqual((first["granted"], first["probe"]), (True, True))
        self.assertFalse(second["granted"])
        self.settle(probe=True)
        self.assertEqual(self.granted(3), [True] * 3)

    def test_it_stays_open_longer_each_time_that_one_fails(self):
        self.fail(3)
        for expected in (60, 120, 240, 480, 600, 600):
            self.later(minutes=11)
            self.assertTrue(self.reserve()["probe"])
            self.fail(probe=True)
            self.assertEqual(self.reserve()["wait_seconds"], expected)

    def test_calls_already_out_do_not_each_make_it_longer(self):
        self.fail(8)
        self.assertEqual(self.reserve()["wait_seconds"], 30)

    def test_a_caller_that_died_while_trying_does_not_hold_it_shut(self):
        self.fail(3)
        self.later(seconds=31)
        self.reserve()
        self.later(seconds=94)
        self.assertFalse(self.reserve()["granted"])
        self.later(seconds=2)
        self.assertTrue(self.reserve()["probe"])

    def test_a_timeout_opens_it_at_once(self):
        self.fail(trip=1)
        self.assertEqual(self.reserve()["reason"], "breaker open")

    def test_a_refusal_that_would_not_fit_does_not_use_up_the_try(self):
        self.limits = {"requests_minute": 1}
        self.reserve()
        self.fail(3)
        self.later(seconds=31)
        self.assertFalse(self.reserve()["granted"])
        self.later(seconds=30)
        self.assertTrue(self.reserve()["probe"])


class TestManyCallers(CapacityTest):
    """Through the api's own code, in as many threads."""

    def candidate(self, **limits) -> Candidate:
        return Candidate("groq", f"groq/{self.name}", (0, 0), Budget(self.name, **limits))

    def test_no_request_or_token_is_given_out_twice(self):
        budget = Budget(self.name, requests_day=20, tokens_minute=8000)
        grants = self.at_once(*[lambda: capacity.reserve(budget, 100)] * 40)
        self.assertEqual(sum(g.granted for g in grants), 20)
        self.assertAlmostEqual(self.left("requests_day"), 0, delta=0.1)

    def test_a_caller_that_waited_for_the_lock_uses_the_time_it_got_it(self):
        """now() is fixed when a transaction starts, so one that queued behind
        another would refill from before the other's time."""
        self.limits = {"requests_minute": 6000}
        reserve = "select * from llm_reserve(%s, %s, null, 0, 95)"
        args = [self.name, Jsonb(self.limits)]
        self.db.execute(reserve, args)
        with psycopg.connect(LOCAL_DATABASE_URL) as holder:
            holder.execute("select 1 from llm_budget where budget = %s for update", [self.name])
            waiting = threading.Thread(target=lambda: capacity.reserve(
                Budget(self.name, requests_minute=6000), 0))
            waiting.start()
            waiting.join(0.5)
            self.assertTrue(waiting.is_alive(), "it did not wait for the lock")
            released = holder.execute("select clock_timestamp()").fetchone()[0]
        waiting.join(10)
        [bucket] = self.db.execute(
            "select refilled_at::text from llm_bucket where budget = %s", [self.name]
        ).fetchall()
        self.assertGreaterEqual(datetime.fromisoformat(bucket["refilled_at"]), released)

    def test_a_provider_with_limits_never_has_to_refuse(self):
        """A fake provider that counts for itself, and many calls at once."""
        allowed, asked = 10, []
        lock = threading.Lock()

        def send(candidate, messages, **_):
            with lock:
                asked.append(1)
                if len(asked) > allowed:
                    raise ProviderError("too many", kind="limited", retry_after=60)
            return Reply("ok", [], "stop", 10, 10)

        def call():
            router = Router([self.candidate(requests_day=allowed)], expected_output=0, send=send)
            try:
                return router.complete(HELLO).text
            except ProvidersUnavailable:
                return "wait"

        answers = self.at_once(*[call] * 30)
        self.assertEqual((answers.count("ok"), len(asked)), (allowed, allowed))

    def test_only_one_caller_tries_a_provider_that_was_down(self):
        budget = Budget(self.name)
        for _ in range(3):
            capacity.failed(budget, capacity.reserve(budget, 0), ProviderError("503", kind="down"))
        self.db.execute(
            "update llm_budget set open_until = now() - interval '1 second' where budget = %s", [self.name]
        )
        grants = self.at_once(*[lambda: capacity.reserve(budget, 0)] * 20)
        self.assertEqual([g.probe for g in grants if g.granted], [True])

    def test_a_reply_is_kept_when_the_count_cannot_be_saved(self):
        budget = Budget(self.name)
        grant = capacity.reserve(budget, 0)
        reply = Reply("ok", [], "stop", 1, 1, {"no_such_metric": {"capacity": 1, "remaining": 1}})
        with self.assertLogs("clockwork.llm", "ERROR"):
            capacity.answered(budget, grant, reply)


class TestWhatIsGivenBack(CapacityTest):
    def after(self, settle, *args):
        """Requests and tokens left of 10 and 6000 once a call of 1000 settles."""
        budget = Budget(self.name, requests_day=10, tokens_day=6000)
        settle(budget, capacity.reserve(budget, 1000), *args)
        left = [round(self.left(m), -1 if m == "tokens_day" else 1) for m in ("requests_day", "tokens_day")]
        self.db.execute("delete from llm_budget where budget = %s", [self.name])
        return left

    def test_by_how_the_call_ended(self):
        def error(kind):
            return ProviderError(kind, kind=kind)

        self.assertEqual(self.after(capacity.answered, Reply("", [], "stop", 100, 200)), [9, 5700])
        self.assertEqual(self.after(capacity.answered, Reply("", [], "stop", 0, 0)), [9, 5000])
        for kind in ("limited", "too_large"):  # turned away: it cost nothing
            self.assertEqual(self.after(capacity.failed, error(kind)), [10, 6000], kind)
        for kind in ("down", "timeout", "rejected", "unusable"):  # it may have
            self.assertEqual(self.after(capacity.failed, error(kind)), [9, 5000], kind)


class TestWhoMayLook(CapacityTest):
    def test_no_workspace_can_read_or_spend_it(self):
        self.reserve()
        for role in ("clockwork_user", "authenticated", "anon"):
            for statement in (
                "select * from llm_budget",
                "update llm_bucket set remaining = 0",
                "select * from llm_reserve('x', '{}', null, 0, 95)",
            ):
                with self.subTest(role=role, statement=statement), psycopg.connect(LOCAL_DATABASE_URL) as conn:
                    conn.execute(f"set role {role}")
                    with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                        conn.execute(statement)


if __name__ == "__main__":
    unittest.main()
