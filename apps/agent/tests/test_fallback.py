"""Which provider answers, and what happens when one will not.

The fakes raise LiteLLM's real error classes, for the reason given in
test_retry: matching is by `isinstance`.
"""

import asyncio
import unittest
from unittest import mock

from litellm.exceptions import MidStreamFallbackError, RateLimitError, ServiceUnavailableError

from clockwork.fallback import Candidate, Cooldowns, FallbackModel
from clockwork.retry import ProvidersUnavailable, call_with_retry, root_rate_limit_error

FIRST = Candidate("groq", "groq/model-a", (1.0, 2.0))
SECOND = Candidate("gemini", "gemini/model-b", (3.0, 4.0))

START = {"messageStart": {"role": "assistant"}}
DELTA = {"contentBlockDelta": {"delta": {"text": "hi"}}}
USAGE = {"metadata": {"usage": {"inputTokens": 100, "outputTokens": 20, "totalTokens": 120}}}


def limit(retry_after: str | None = None) -> RateLimitError:
    exc = RateLimitError(message="slow down", llm_provider="groq", model="model-a")
    if retry_after:
        exc.response.headers["retry-after"] = retry_after
    return exc


class FakeModel:
    """Each call takes the next item: an exception to raise, or events to send."""

    def __init__(self, *calls):
        self.calls = list(calls)
        self.count = 0

    async def stream(self, *args, **kwargs):
        self.count += 1
        outcome = self.calls.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        for event in outcome:
            if isinstance(event, Exception):
                raise event
            yield event


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def run(model: FallbackModel) -> list:
    async def collect():
        return [event async for event in model.stream([])]

    return asyncio.run(collect())


class TestFallback(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.limits = Cooldowns(self.clock)

    def model(self, first: FakeModel, second: FakeModel, **kwargs) -> FallbackModel:
        return FallbackModel([(FIRST, first), (SECOND, second)], limits=self.limits, **kwargs)

    def test_the_first_provider_answers_when_it_can(self):
        second = FakeModel()
        model = self.model(FakeModel([START, DELTA, USAGE]), second)
        self.assertEqual(run(model), [START, DELTA, USAGE])
        self.assertEqual(second.count, 0)
        [used] = model.usage()
        self.assertEqual(used.candidate, FIRST)
        self.assertEqual((used.requests, used.input_tokens, used.output_tokens), (1, 100, 20))

    def test_a_rate_limit_falls_through_to_the_next(self):
        model = self.model(FakeModel(limit()), FakeModel([START, DELTA, USAGE]))
        self.assertEqual(run(model), [START, DELTA, USAGE])
        self.assertEqual([u.candidate for u in model.usage()], [SECOND])

    def test_a_refusal_after_message_start_still_falls_through(self):
        """What Gemini does through LiteLLM: the request is only sent when the
        stream is read, after Strands has already announced the message."""
        model = self.model(FakeModel([START, limit()]), FakeModel([START, DELTA]))
        self.assertEqual(run(model), [START, DELTA])
        self.assertEqual([u.candidate for u in model.usage()], [SECOND])

    def test_one_provider_cannot_change_what_the_next_is_sent(self):
        """LiteLLM rewrites tool schemas in place for Gemini. Seen live: every
        call that then fell back to Groq was refused as a bad tool call."""
        seen = []

        class Rewrites:
            async def stream(self, messages, tool_specs, *args, **kwargs):
                tool_specs[0]["type"] = "rewritten"
                raise limit()
                yield

        class Records:
            async def stream(self, messages, tool_specs, *args, **kwargs):
                seen.append(tool_specs[0]["type"])
                yield START
                yield DELTA

        specs = [{"type": "original"}]
        model = FallbackModel([(FIRST, Rewrites()), (SECOND, Records())], limits=self.limits)

        async def consume():
            return [event async for event in model.stream([], specs)]

        asyncio.run(consume())
        self.assertEqual(seen, ["original"])
        self.assertEqual(specs, [{"type": "original"}])

    def test_a_wrapped_rate_limit_keeps_its_wait(self):
        """How LiteLLM reports a limit found while reading a Gemini stream."""
        wrapped = MidStreamFallbackError(
            message="stream failed",
            model="model-a",
            llm_provider="groq",
            original_exception=limit("45"),
        )
        model = self.model(FakeModel([START, wrapped]), FakeModel([START, DELTA]))
        self.assertEqual(run(model), [START, DELTA])
        self.assertEqual(self.limits.remaining(FIRST), 45)

    def test_a_limited_provider_is_not_called_until_retry_after_passes(self):
        first = FakeModel(limit("120"), [START, DELTA])
        second = FakeModel([START, DELTA], [START, DELTA])
        run(self.model(first, second))
        self.clock.now = 119
        run(self.model(first, second))
        self.assertEqual((first.count, second.count), (1, 2))
        self.clock.now = 121
        run(self.model(first, second))
        self.assertEqual((first.count, second.count), (2, 2))

    def test_an_outage_falls_through_without_a_cooldown(self):
        down = ServiceUnavailableError(message="down", llm_provider="groq", model="model-a")
        model = self.model(FakeModel(down), FakeModel([START, DELTA]))
        self.assertEqual(run(model), [START, DELTA])
        self.assertEqual(self.limits.remaining(FIRST), 0)

    def test_all_limited_reports_the_shortest_wait(self):
        model = self.model(FakeModel(limit("90")), FakeModel(limit("12")))
        with self.assertRaises(ProvidersUnavailable) as caught:
            run(model)
        self.assertEqual(caught.exception.retry_after, 12)
        self.assertIsNotNone(root_rate_limit_error(caught.exception))

    def test_all_down_raises_the_provider_error(self):
        down = ServiceUnavailableError(message="down", llm_provider="groq", model="model-a")
        with self.assertRaises(ServiceUnavailableError):
            run(self.model(FakeModel(down), FakeModel(down)))

    def test_a_bug_is_not_hidden_by_another_provider(self):
        second = FakeModel()
        with self.assertRaises(KeyError):
            run(self.model(FakeModel(KeyError("oops")), second))
        self.assertEqual(second.count, 0)

    def test_no_fallback_once_the_reply_has_started(self):
        second = FakeModel()
        model = self.model(FakeModel([START, DELTA, limit("30")]), second)
        with self.assertRaises(RateLimitError):
            run(model)
        self.assertEqual(second.count, 0)
        self.assertEqual(self.limits.remaining(FIRST), 30)

    def test_a_forced_limit_skips_the_provider_without_calling_it(self):
        first = FakeModel()
        model = self.model(first, FakeModel([START, DELTA]), forced_429=frozenset({"groq"}))
        self.assertEqual(run(model), [START, DELTA])
        self.assertEqual(first.count, 0)


class TestLongWaits(unittest.TestCase):
    def test_a_spent_daily_quota_is_not_slept_on(self):
        def exhausted():
            raise ProvidersUnavailable("all limited", retry_after=3600)

        with mock.patch("clockwork.retry.time.sleep") as sleep:
            with self.assertRaises(ProvidersUnavailable):
                call_with_retry(exhausted)
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
