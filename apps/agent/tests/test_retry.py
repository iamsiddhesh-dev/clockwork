"""Which failures are worth trying again, and for how long."""

import unittest
from unittest import mock

from clockwork.llm.errors import ProvidersUnavailable
from clockwork.retry import call_with_retry, is_tool_use_failure, root_rate_limit_error


def rate_limit(retry_after: float = 5) -> ProvidersUnavailable:
    """The class production raises: matching is by `isinstance`, so a
    stand-in would prove only that the stand-in matches itself."""
    return ProvidersUnavailable("no capacity", retry_after)


def wrapped(error: BaseException) -> RuntimeError:
    outer = RuntimeError("the tool failed")
    outer.__cause__ = error
    return outer


class TestFinding(unittest.TestCase):
    def test_a_rate_limit_however_deep(self):
        for error in (rate_limit(), wrapped(rate_limit()), wrapped(wrapped(rate_limit()))):
            self.assertIsNotNone(root_rate_limit_error(error))

    def test_ordinary_errors_are_not_rate_limits(self):
        self.assertIsNone(root_rate_limit_error(ValueError("opportunity not found")))
        self.assertIsNone(root_rate_limit_error(wrapped(KeyError("body"))))

    def test_a_cycle_does_not_hang(self):
        """Chain walking must terminate even on a self-referential cause,
        or a retry helper becomes an infinite loop in production."""
        a = RuntimeError("a")
        b = RuntimeError("b")
        a.__cause__ = b
        b.__cause__ = a
        self.assertIsNone(root_rate_limit_error(a))

    def test_a_malformed_tool_call(self):
        self.assertTrue(is_tool_use_failure(wrapped(Exception("400 tool_use_failed"))))
        self.assertFalse(is_tool_use_failure(ValueError("deal not found")))


class TestLongWaits(unittest.TestCase):
    def calls(self, *outcomes):
        with mock.patch("clockwork.retry.time.sleep") as sleep:
            fn = mock.Mock(side_effect=outcomes)
            try:
                return call_with_retry(fn), [c.args[0] for c in sleep.call_args_list]
            except (ProvidersUnavailable, KeyError):
                return None, [c.args[0] for c in sleep.call_args_list]

    def test_a_short_wait_is_slept_on(self):
        self.assertEqual(self.calls(rate_limit(12), "done"), ("done", [12]))

    def test_a_spent_daily_quota_is_not(self):
        self.assertEqual(self.calls(rate_limit(3600)), (None, []))

    def test_a_real_bug_is_not_tried_again(self):
        self.assertEqual(self.calls(KeyError("thread_id"), "done"), (None, []))


if __name__ == "__main__":
    unittest.main()
