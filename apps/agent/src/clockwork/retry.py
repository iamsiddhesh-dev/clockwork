"""Retry-with-backoff for transient model-call failures.

The gateway (llm/) already moves a call to the next provider. What reaches
here is what no provider would take: every allowance is spent for now, or the
last one failed. `call_with_retry` waits out the first kind when the wait is
short. A longer one is raised, and the job goes back to the queue
(`transient_error`, worker.py) rather than keep a worker asleep.
"""

import time
from typing import Callable, TypeVar

from psycopg import OperationalError

from .llm.errors import ProviderError, ProvidersUnavailable

T = TypeVar("T")

MAX_ATTEMPTS = 3

# Groq answers with this when the model emits a tool call that doesn't
# match the requested schema. It is a per-generation fluke -- the same
# prompt usually succeeds on the next attempt -- and it is refused by the
# provider, so there is no reply to validate.
TOOL_USE_FAILED = "tool_use_failed"
TOOL_USE_BACKOFF_SECONDS = 2.0


# Longest to sleep waiting for a limit to clear. A per-minute limit usually
# clears within this; a spent daily quota does not, and sleeping on it would
# only run the job into the serverless time limit.
MAX_WAIT_SECONDS = 30.0


#: A wait longer than this is not worth keeping a person for: work that has a
#: stand-in that needs no model uses it (docs/adr/0013).
SHORT_WAIT_SECONDS = 120.0


class TryLater(Exception):
    """Trouble elsewhere that passes, from anything but a model. The message
    is fit to show a person.

    `free` is a wait that is nobody's fault, such as a limit that names its
    own end: the job waits it out without spending an attempt.
    """

    def __init__(self, message: str, *, retry_after: float = 0.0, free: bool = False):
        super().__init__(message)
        self.retry_after = retry_after
        self.free = free


def _chain(exc: BaseException):
    """Yield `exc` and everything it was raised from or while handling."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def root_rate_limit_error(exc: BaseException) -> ProvidersUnavailable | None:
    """Anywhere in `exc`'s chain: no provider had capacity for the call."""
    for item in _chain(exc):
        if isinstance(item, ProvidersUnavailable):
            return item
    return None


def long_wait(exc: BaseException) -> float | None:
    """Seconds until a model has room, if that is too long to wait."""
    limited = root_rate_limit_error(exc)
    if limited is None or limited.retry_after <= SHORT_WAIT_SECONDS:
        return None
    return limited.retry_after


def is_tool_use_failure(exc: BaseException) -> bool:
    return any(TOOL_USE_FAILED in str(item) for item in _chain(exc))


def call_with_retry(fn: Callable[[], T], *, max_attempts: int = MAX_ATTEMPTS) -> T:
    """Call `fn()`, retrying transient model failures -- no capacity
    (for as long as the gateway says) or a malformed tool call.
    Anything else re-raises immediately: a real bug should fail fast, not
    be attempted three times."""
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
    if isinstance(exc, TryLater):
        return exc
    # The last provider tried was in trouble, and none was merely out of room.
    for item in _chain(exc):
        if isinstance(item, ProviderError) and item.outage:
            return item
    # Connection lost, no free connection, or a transaction postgres aborted.
    if isinstance(exc, OperationalError):
        return exc
    text = f"{type(exc).__name__}: {exc}"
    return exc if any(marker in text for marker in _TRANSIENT_MARKERS) else None
