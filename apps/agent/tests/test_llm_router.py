"""Which provider answers, and what happens when one will not."""

import math
import unittest

from clockwork.llm.capacity import Grant
from clockwork.llm.client import Reply
from clockwork.llm.errors import ProviderError, ProvidersUnavailable, RequestTooLarge
from clockwork.llm.providers import Budget, Candidate
from clockwork.llm.router import Router

FIRST = Candidate("groq", "groq/a", (1.0, 2.0), Budget("a"))
SECOND = Candidate("gemini", "gemini/b", (3.0, 4.0), Budget("b"))
HELLO = [{"role": "user", "content": "hello"}]


def reply(text="hi") -> Reply:
    return Reply(text, [], "stop", 100, 20)


def error(kind, retry_after=0.0) -> ProviderError:
    return ProviderError(kind, kind=kind, retry_after=retry_after)


class FakeCapacity:
    """Grants everything but the budgets named, which must wait that long."""

    def __init__(self, waits):
        self.waits = waits
        self.log = []

    def reserve(self, budget, tokens):
        self.log.append(("reserve", budget.name))
        wait = self.waits.get(budget.name, 0.0)
        return Grant(not wait, wait, "spent" if wait else None, tokens, False)

    def answered(self, budget, grant, reply):
        self.log.append(("answered", budget.name))

    def failed(self, budget, grant, exc):
        self.log.append((exc.kind, budget.name))


class RouterTest(unittest.TestCase):
    def router(self, *outcomes, waits=None, **kw) -> Router:
        self.asked = []
        self.capacity = FakeCapacity(waits or {})
        left = list(outcomes)

        def send(candidate, messages, **_):
            self.asked.append(candidate)
            outcome = left.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        return Router(
            [FIRST, SECOND], expected_output=100, send=send, capacity=self.capacity, **kw
        )

    def test_who_was_passed_over_and_why_goes_with_the_reply(self):
        router = self.router(reply(), waits={"a": 30.0})
        self.assertEqual(router.complete(HELLO).passed_over, ("groq/a (spent)",))
        router = self.router(error("down"), reply())
        self.assertEqual(router.complete(HELLO).passed_over, ("groq/a (down)",))

    def test_who_was_passed_over_goes_with_the_refusal_too(self):
        router = self.router(error("limited", 40), waits={"b": 30.0})
        with self.assertRaises(ProvidersUnavailable) as raised:
            router.complete(HELLO)
        self.assertEqual(
            raised.exception.passed_over, ("groq/a (rate limited)", "gemini/b (spent)")
        )

    def test_the_first_with_room_answers(self):
        router = self.router(reply())
        answer = router.complete(HELLO)
        self.assertEqual((answer.text, answer.candidate), ("hi", FIRST))
        self.assertEqual(self.asked, [FIRST])

    def test_one_without_room_is_not_called(self):
        router = self.router(reply(), waits={"a": 30})
        router.complete(HELLO)
        self.assertEqual(self.asked, [SECOND])

    def test_any_failure_moves_to_the_next_and_is_settled(self):
        for kind in ("limited", "too_large", "down", "unusable", "timeout", "rejected"):
            with self.subTest(kind):
                router = self.router(error(kind), reply())
                self.assertEqual(router.complete(HELLO).candidate, SECOND)
                self.assertEqual(self.asked, [FIRST, SECOND])
                self.assertEqual(self.capacity.log, [
                    ("reserve", "a"), (kind, "a"), ("reserve", "b"), ("answered", "b"),
                ])

    def test_a_bug_is_not_hidden_by_another_provider(self):
        with self.assertRaises(KeyError):
            self.router(KeyError("oops"), reply()).complete(HELLO)
        self.assertEqual(self.asked, [FIRST])

    def test_no_room_anywhere_reports_the_shortest_wait(self):
        with self.assertRaises(ProvidersUnavailable) as caught:
            self.router(waits={"a": 90, "b": 12}).complete(HELLO)
        self.assertEqual(caught.exception.retry_after, 12)

    def test_a_refusal_counts_towards_the_shortest_wait(self):
        with self.assertRaises(ProvidersUnavailable) as caught:
            self.router(error("limited", 7), waits={"b": 12}).complete(HELLO)
        self.assertEqual(caught.exception.retry_after, 7)

    def test_a_request_that_never_fits_is_not_waited_for(self):
        with self.assertRaises(ProvidersUnavailable) as caught:
            self.router(waits={"a": math.inf, "b": 12}).complete(HELLO)
        self.assertEqual(caught.exception.retry_after, 12)
        with self.assertRaises(RequestTooLarge):
            self.router(waits={"a": math.inf, "b": math.inf}).complete(HELLO)

    def test_all_down_raises_the_last_failure(self):
        with self.assertRaises(ProviderError) as caught:
            self.router(error("down"), error("down")).complete(HELLO)
        self.assertTrue(caught.exception.outage)

    def test_a_forced_limit_skips_the_provider_and_its_budget(self):
        self.router(reply(), forced_429=frozenset({"groq"})).complete(HELLO)
        self.assertEqual(self.asked, [SECOND])
        self.assertNotIn(("reserve", "a"), self.capacity.log)


if __name__ == "__main__":
    unittest.main()
