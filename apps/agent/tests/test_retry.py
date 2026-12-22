"""The retry helper's exception-chain walk.

This exists because of a bug that shipped and never fired. The first
version caught the rate limit directly, which looks obviously correct
and is wrong: Strands does not let the provider's exception through. It
raises `EventLoopException`, which merely *holds* the original as
`.original_exception` and is not a subclass of it.

The original unit test passed because it raised that error unwrapped,
synthetically -- testing the helper against a shape production never
produces. So every test here wraps the way Strands actually wraps, and
`test_wrapped_is_not_a_subclass` pins down the exact false assumption.
"""

import unittest
from unittest import mock

from clockwork.llm.errors import ProvidersUnavailable
from clockwork.retry import call_with_retry, is_tool_use_failure, root_rate_limit_error


def rate_limit(retry_after: float = 5) -> ProvidersUnavailable:
    """The class production raises: matching is by `isinstance`, so a
    stand-in would prove only that the stand-in matches itself."""
    return ProvidersUnavailable("no capacity", retry_after)


class FakeEventLoopException(Exception):
    """How Strands wraps a provider error: holds it, is not it."""

    def __init__(self, original):
        super().__init__(f"Event loop failed: {original}")
        self.original_exception = original


class TestWrapping(unittest.TestCase):
    def test_wrapped_is_not_a_subclass(self):
        """The assumption the original bug rested on, written down so it
        cannot quietly come back."""
        wrapped = FakeEventLoopException(rate_limit())
        self.assertNotIsInstance(wrapped, ProvidersUnavailable)

    def test_finds_a_rate_limit_through_the_wrapper(self):
        wrapped = FakeEventLoopException(rate_limit())
        self.assertIsNotNone(root_rate_limit_error(wrapped))

    def test_finds_a_rate_limit_through_a_cause_chain(self):
        try:
            try:
                raise rate_limit()
            except ProvidersUnavailable as exc:
                raise RuntimeError("tool failed") from exc
        except RuntimeError as outer:
            self.assertIsNotNone(root_rate_limit_error(outer))

    def test_finds_a_rate_limit_nested_two_deep(self):
        wrapped = FakeEventLoopException(FakeEventLoopException(rate_limit()))
        self.assertIsNotNone(root_rate_limit_error(wrapped))

    def test_ordinary_errors_are_not_rate_limits(self):
        self.assertIsNone(root_rate_limit_error(ValueError("opportunity not found")))
        self.assertIsNone(root_rate_limit_error(FakeEventLoopException(KeyError("body"))))

    def test_a_cycle_does_not_hang(self):
        """Chain walking must terminate even on a self-referential cause,
        or a retry helper becomes an infinite loop in production."""
        a = RuntimeError("a")
        b = RuntimeError("b")
        a.__cause__ = b
        b.__cause__ = a
        self.assertIsNone(root_rate_limit_error(a))


class TestToolUseFailure(unittest.TestCase):
    def test_detects_a_malformed_tool_call(self):
        wrapped = FakeEventLoopException(Exception("An error occurred: tool_use_failed"))
        self.assertTrue(is_tool_use_failure(wrapped))

    def test_plain_errors_are_not_tool_use_failures(self):
        self.assertFalse(is_tool_use_failure(ValueError("deal not found")))


class TestLongWaits(unittest.TestCase):
    def calls(self, *outcomes):
        with mock.patch("clockwork.retry.time.sleep") as sleep:
            fn = mock.Mock(side_effect=outcomes)
            try:
                return call_with_retry(fn), [c.args[0] for c in sleep.call_args_list]
            except ProvidersUnavailable:
                return None, [c.args[0] for c in sleep.call_args_list]

    def test_a_short_wait_is_slept_on(self):
        wrapped = FakeEventLoopException(rate_limit(12))
        self.assertEqual(self.calls(wrapped, "done"), ("done", [12]))

    def test_a_spent_daily_quota_is_not(self):
        self.assertEqual(self.calls(rate_limit(3600)), (None, []))


if __name__ == "__main__":
    unittest.main()
