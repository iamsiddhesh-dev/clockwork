"""What can go wrong with a model call, told apart by what to do about it."""

from typing import Literal

#: limited     the allowance is spent: wait, it says how long
#: too_large   this request will never fit this allowance, so do not wait
#: down        the provider is in trouble: an outage, an error page, a dead line
#: unusable    down until somebody acts: a bad key, a model that was removed
#: timeout     no answer in time, which cost the caller all of that time
#: rejected    it is up and will not do this one: a bad request or tool call
Kind = Literal["limited", "too_large", "down", "unusable", "timeout", "rejected"]


class ProviderError(Exception):
    """One provider did not answer."""

    def __init__(
        self,
        message: str,
        *,
        kind: Kind,
        retry_after: float = 0.0,
        observed: dict[str, dict[str, float]] | None = None,
    ):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after
        self.observed = observed or {}

    @property
    def outage(self) -> bool:
        return self.kind in ("down", "unusable", "timeout")


class ProvidersUnavailable(Exception):
    """No provider for a role will take a call now. `retry_after` is how long
    until the first of them should."""

    def __init__(self, message: str, retry_after: float, passed_over: tuple[str, ...] = ()):
        super().__init__(message)
        self.retry_after = retry_after
        #: Each candidate, with why it did not answer.
        self.passed_over = passed_over


class RequestTooLarge(Exception):
    """No provider for a role could ever take this call."""
