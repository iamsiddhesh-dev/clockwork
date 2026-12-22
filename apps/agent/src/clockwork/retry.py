"""Retry-with-backoff for transient model-call failures.

The gateway (llm/) already moves a call to the next provider. What reaches
here is what no provider would take: every allowance is spent for now, or the
last one failed. `call_with_retry` waits out the first kind when the wait is
short, for every Agent(...) invocation in `ledger.invoke_model`.

**Why the exception-chain walk matters.** Strands does not let an exception
through untouched: `agent(...)` raises `EventLoopException`, which merely
*holds* the original as `.original_exception` and is not a subclass of it.
The first version of this module caught the rate limit directly and therefore
never fired against a real call -- it passed its own unit test only because
that test raised the error unwrapped, which is not the shape Strands
produces. Match on the whole cause chain, never the top-level type.
"""

import time
from typing import Callable, TypeVar

from psycopg import OperationalError

from .llm.errors import ProviderError, ProvidersUnavailable

T = TypeVar("T")

MAX_ATTEMPTS = 3

# Groq answers with this when the model emits a tool call that doesn't
# match the requested schema. It is a per-generation fluke -- the same
# prompt usually succeeds on the next attempt -- and it surfaces from
# inside the SDK's own parsing, so it never reaches result validation.
TOOL_USE_FAILED = "tool_use_failed"
TOOL_USE_BACKOFF_SECONDS = 2.0


# Longest a request handler will sleep waiting for a limit to clear. A
# per-minute limit clears within this; a spent daily quota does not, and
# sleeping on it would only run the request into the serverless time limit.
MAX_WAIT_SECONDS = 30.0

# The orchestrator's delays add up to about a minute, so a limit that clears
# later than that is not worth retrying.
MAX_ORCHESTRATOR_WAIT_SECONDS = 60.0


def _chain(exc: BaseException):
    """Yield `exc` and everything it wraps: Strands' own
    `.original_exception` plus the standard `__cause__`/`__context__`."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        nested = getattr(current, "original_exception", None)
        if isinstance(nested, BaseException):
            current = nested
            continue
        current = current.__cause__ or current.__context__


def root_rate_limit_error(exc: BaseException) -> ProvidersUnavailable | None:
    """Anywhere in `exc`'s chain: no provider had capacity for the call."""
    for item in _chain(exc):
        if isinstance(item, ProvidersUnavailable):
            return item
    return None


def is_tool_use_failure(exc: BaseException) -> bool:
    return any(TOOL_USE_FAILED in str(item) for item in _chain(exc))


def call_with_retry(fn: Callable[[], T], *, max_attempts: int = MAX_ATTEMPTS) -> T:
    """Call `fn()`, retrying transient model failures -- no capacity
    (for as long as the gateway says) or a malformed tool call.
    Anything else re-raises immediately: a real bug should fail fast, not
    be attempted three times. Callers (run_agent, invoke_model) already
    turn an uncaught exception into a failed agent_run, never a crash."""
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except Exception as exc:
            rate_limited = root_rate_limit_error(exc)
            if rate_limited is not None:
                backoff = rate_limited.retry_after
                if backoff > MAX_WAIT_SECONDS:
                    raise
            elif is_tool_use_failure(exc):
                backoff = TOOL_USE_BACKOFF_SECONDS
            else:
                raise  # not transient -- surface it now

            if attempt == max_attempts:
                raise
            time.sleep(backoff)

    raise AssertionError("unreachable")  # pragma: no cover


# The orchestrator's rate-limit retry. Its prompt grows with every tool it
# calls, so a single run can spend Groq's free 8k tokens a minute on its
# own three or four calls in, and a 429 there used to fail the whole run
# -- a pasted client reply went unanswered. Retrying the *whole* run is
# unsafe (tools already ran), but retrying the one model call that was
# refused is not: nothing has happened for it yet. Strands already does
# exactly that through its retry hook; it just only recognises its own
# throttle exception, not the gateway's.
ORCHESTRATOR_RETRY_ATTEMPTS = 5
ORCHESTRATOR_RETRY_DELAY_SECONDS = 5  # then 10, 20, 40


def orchestrator_retry_strategy():
    """A Strands `ModelRetryStrategy` that also waits for capacity."""
    from strands.agent import ModelRetryStrategy

    class _RateLimitAware(ModelRetryStrategy):
        def is_retryable(self, exception: Exception) -> bool:
            limited = root_rate_limit_error(exception)
            if limited is not None:
                return limited.retry_after <= MAX_ORCHESTRATOR_WAIT_SECONDS
            return super().is_retryable(exception) or is_tool_use_failure(exception)

    return _RateLimitAware(
        max_attempts=ORCHESTRATOR_RETRY_ATTEMPTS,
        initial_delay=ORCHESTRATOR_RETRY_DELAY_SECONDS,
        max_delay=60,
    )


_TRANSIENT_MARKERS = (
    "Gateway Timeout", "'code': 502", "'code': 503", "'code': 504",
    "ReadError", "ConnectError", "RemoteProtocolError",
)


def transient_error(exc: BaseException) -> BaseException | None:
    """A rate limit, or a database/network hiccup worth trying again.

    A live payment check once failed on a single "504 Gateway Timeout"; the
    same call succeeded two seconds later. The worker sends a job that fails
    this way back to the queue; anything else is a real failure and goes
    straight to the dead letter list.
    """
    rate_limit_exc = root_rate_limit_error(exc)
    if rate_limit_exc is not None:
        return rate_limit_exc
    # The last provider tried was in trouble, and none was merely out of room.
    for item in _chain(exc):
        if isinstance(item, ProviderError) and item.outage:
            return item
    # Connection lost, no free connection, or a transaction postgres aborted.
    if isinstance(exc, OperationalError):
        return exc
    text = f"{type(exc).__name__}: {exc}"
    return exc if any(marker in text for marker in _TRANSIENT_MARKERS) else None
