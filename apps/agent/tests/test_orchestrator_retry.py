"""The orchestrator's per-call retry recognises a provider rate limit.

Shaped like the real failure: Strands hands the retry hook the gateway's
error, often wrapped, never its own ModelThrottledException.
"""

import unittest

from clockwork.llm.errors import ProvidersUnavailable
from clockwork.retry import orchestrator_retry_strategy


def wrapped(retry_after: float) -> RuntimeError:
    outer = RuntimeError("event loop cycle failed")
    outer.__cause__ = ProvidersUnavailable("no capacity", retry_after)
    return outer


class OrchestratorRetryTest(unittest.TestCase):
    def test_retries_when_the_wait_is_short(self):
        self.assertTrue(orchestrator_retry_strategy().is_retryable(wrapped(12)))

    def test_does_not_wait_for_tomorrow(self):
        self.assertFalse(orchestrator_retry_strategy().is_retryable(wrapped(3600)))

    def test_does_not_retry_a_real_bug(self):
        self.assertFalse(orchestrator_retry_strategy().is_retryable(KeyError("thread_id")))


if __name__ == "__main__":
    unittest.main()
