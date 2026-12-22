"""Give a call to the first provider with room for it.

Per request, not per run: an agent half way through a run moves to the next
provider with its transcript intact.
"""

import json
import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

from ..context import read_email
from . import capacity as shared_capacity
from . import client
from .client import DEFAULT_WAIT_SECONDS, Reply
from .errors import ProviderError, ProvidersUnavailable, RequestTooLarge
from .providers import MAY_READ_EMAIL, Candidate

logger = logging.getLogger("clockwork.llm")


def estimate_tokens(messages: list[dict], tools: list[dict] | None) -> int:
    """Roughly what the request will be counted as. High rather than low: a
    call that reserved too little is refused, and what is over is given back."""
    return 100 + len(json.dumps([messages, tools or []], ensure_ascii=False)) // 4


def _plain(reason: str) -> str:
    """A bucket's reason (db/021) as a person reads it in the run trace."""
    for metric, words in (
        ("requests_minute", "minute's requests"), ("tokens_minute", "minute's tokens"),
        ("requests_day", "day's requests"), ("tokens_day", "day's tokens"),
    ):
        reason = reason.replace(metric, words)
    return reason.replace(" spent", " used up")


_FAILED = {
    "limited": "rate limited", "too_large": "request too large", "down": "down",
    "unusable": "not usable", "timeout": "no reply", "rejected": "refused it",
}


class Router:
    def __init__(
        self,
        candidates: Sequence[Candidate],
        *,
        expected_output: int,
        params: Callable[[Candidate], dict[str, Any]] = lambda candidate: {},
        forced_429: frozenset[str] = frozenset(),
        send: Callable[..., Reply] = client.send,
        capacity: Any = shared_capacity,
        email_candidates: Sequence[Candidate] | None = None,
    ):
        """`expected_output`: tokens to set aside for the reply.
        `email_candidates`: who is asked instead once a client's words have
        been read. Whatever it says, only `MAY_READ_EMAIL` providers are."""
        if not candidates:
            raise RuntimeError("no model provider is configured for this role")
        self.candidates = list(candidates)
        self._email_candidates = list(candidates if email_candidates is None else email_candidates)
        self._expected_output = expected_output
        self._params = params
        self._forced_429 = forced_429
        self._send = send
        self._capacity = capacity

    def _allowed(self) -> list[Candidate]:
        """Asked at each call: a run may read an email half way through."""
        if not read_email():
            return self.candidates
        allowed = [c for c in self._email_candidates if c.provider in MAY_READ_EMAIL]
        if not allowed:
            raise RuntimeError(
                "what a client wrote may only go to Groq or OpenRouter: add GROQ_API_KEY "
                "or OPENROUTER_API_KEY to .env"
            )
        return allowed

    def complete(
        self, messages: list[dict], *, tools: list[dict] | None = None, tool_choice: Any = None
    ) -> Reply:
        tokens = estimate_tokens(messages, tools) + self._expected_output
        waits: list[float] = []
        last_error: ProviderError | None = None
        passed_over: list[str] = []
        for candidate in self._allowed():
            if candidate.provider in self._forced_429:
                waits.append(DEFAULT_WAIT_SECONDS)
                passed_over.append(f"{candidate.model_id} (turned off)")
                continue
            grant = self._capacity.reserve(candidate.budget, tokens)
            if not grant.granted:
                logger.info(
                    "%s skipped: %s, %.1fs", candidate.model_id, grant.reason, grant.wait_seconds
                )
                waits.append(grant.wait_seconds)
                passed_over.append(f"{candidate.model_id} ({_plain(grant.reason or 'no room')})")
                continue
            # Anything but a ProviderError is a bug of ours and is raised. The
            # reservation is then left as spent, and refills with time.
            try:
                reply = self._send(
                    candidate, messages, tools=tools, tool_choice=tool_choice,
                    params=self._params(candidate),
                )
            except ProviderError as exc:
                logger.warning("%s (%s)", exc, exc.kind)
                self._capacity.failed(candidate.budget, grant, exc)
                last_error = exc
                if exc.kind == "limited":
                    waits.append(exc.retry_after)
                passed_over.append(f"{candidate.model_id} ({_FAILED[exc.kind]})")
                continue
            self._capacity.answered(candidate.budget, grant, reply)
            return replace(reply, candidate=candidate, passed_over=tuple(passed_over))

        soonest = min(waits, default=math.inf)
        if soonest < math.inf:
            raise ProvidersUnavailable(
                "every model provider for this call is out of capacity or down", soonest,
                tuple(passed_over),
            ) from last_error
        if last_error is not None:
            raise last_error
        raise RequestTooLarge(f"about {tokens} tokens is more than any provider for this call takes")
