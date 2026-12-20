"""One model, several providers behind it.

`FallbackModel` is a Strands model that holds an ordered list of real ones
and gives each request to the first that will take it. It works per request,
not per run: an orchestrator half way through a run moves to the next
provider with its transcript intact, and no tool is executed twice.

Not LiteLLM's own `fallbacks=`: that reports a bare `Exception` once every
model has failed (so a rate limit can no longer be told apart from a bug),
ignores `Retry-After`, and Strands drops the field saying which model
answered, which the ledger needs.

Cooldowns live in this process. On a serverless host each instance learns a
provider's limit for itself, at the cost of one refused request.
"""

import copy
import logging
import time
from collections.abc import AsyncGenerator, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from strands.models import Model

from .retry import ProvidersUnavailable, retry_after_seconds, root_rate_limit_error

logger = logging.getLogger("clockwork.llm")

# Used when a 429 does not say how long to wait.
DEFAULT_COOLDOWN_SECONDS = 60.0


@dataclass(frozen=True)
class Candidate:
    provider: str  # "groq", "gemini", "openrouter"
    model_id: str  # the LiteLLM id, e.g. "groq/openai/gpt-oss-120b"
    price: tuple[float, float]  # USD per million tokens: (input, output)


@dataclass
class Usage:
    """What one candidate served through one model instance."""

    candidate: Candidate
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class Cooldowns:
    """Which models have said no, and until when."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._until: dict[str, float] = {}

    def set(self, candidate: Candidate, seconds: float) -> None:
        self._until[candidate.model_id] = self._clock() + seconds

    def remaining(self, candidate: Candidate) -> float:
        return max(0.0, self._until.get(candidate.model_id, 0.0) - self._clock())

    def clear(self) -> None:
        self._until.clear()


cooldowns = Cooldowns()


class FallbackModel(Model):
    def __init__(
        self,
        entries: Sequence[tuple[Candidate, Model]],
        *,
        limits: Cooldowns = cooldowns,
        forced_429: frozenset[str] = frozenset(),
    ):
        if not entries:
            raise RuntimeError("no model provider is configured for this role")
        self._entries = list(entries)
        self._limits = limits
        self._forced_429 = forced_429
        self._usage: dict[str, Usage] = {}

    def usage(self) -> list[Usage]:
        """One entry per model that answered, in the order they first did."""
        return list(self._usage.values())

    def get_config(self) -> Any:
        return self._entries[0][1].get_config()

    def update_config(self, **model_config: Any) -> None:
        for _, model in self._entries:
            model.update_config(**model_config)

    def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        # Deprecated in Strands: the agent loop asks for structured output
        # through `stream` with a tool. Kept because the base class requires it.
        return self._entries[0][1].structured_output(
            output_model, prompt, system_prompt, **kwargs
        )

    async def stream(
        self, messages, tool_specs=None, system_prompt=None, **kwargs
    ) -> AsyncGenerator[Any, None]:
        # Imported here: it is slow, and LiteLLM has already loaded it by the
        # time a model call can happen.
        from openai import APIError

        last_error: Exception | None = None
        limited = False
        for candidate, model in self._entries:
            if self._limits.remaining(candidate) > 0:
                limited = True
                continue

            # A copy each: LiteLLM rewrites tool schemas in place when it
            # converts them for Gemini, and the next provider would be sent
            # the rewritten one.
            events = aiter(
                model.stream(
                    copy.deepcopy(messages), copy.deepcopy(tool_specs), system_prompt, **kwargs
                )
            )
            try:
                if candidate.provider in self._forced_429:
                    raise _forced_rate_limit(candidate)
                # Strands announces the message before anything has arrived,
                # and for some providers LiteLLM only sends the request once
                # the stream is read (Gemini does). So a refusal can follow
                # "message start": hold that back until something else does.
                head = [await anext(events)]
                while "messageStart" in head[-1]:
                    head.append(await anext(events))
            except APIError as exc:
                last_error = exc
                if self._note_rate_limit(candidate, exc):
                    limited = True
                logger.warning("%s refused the call: %s", candidate.model_id, str(exc)[:300])
                continue

            # From here the reply has started, so there is no falling back:
            # a second provider would repeat what the caller already has.
            usage = self._usage.setdefault(candidate.model_id, Usage(candidate))
            usage.requests += 1
            try:
                for event in head:
                    _count_tokens(usage, event)
                    yield event
                async for event in events:
                    _count_tokens(usage, event)
                    yield event
            except APIError as exc:
                self._note_rate_limit(candidate, exc)
                raise
            return

        if limited:
            waits = [self._limits.remaining(c) for c, _ in self._entries]
            wait = min((w for w in waits if w > 0), default=DEFAULT_COOLDOWN_SECONDS)
            raise ProvidersUnavailable(
                "every model provider for this call is rate limited", wait
            ) from last_error
        assert last_error is not None  # entries is never empty
        raise last_error

    def _note_rate_limit(self, candidate: Candidate, exc: Exception) -> bool:
        # The error that says how long to wait may be wrapped in another.
        limit = root_rate_limit_error(exc)
        if limit is None:
            return False
        self._limits.set(candidate, retry_after_seconds(limit, default=DEFAULT_COOLDOWN_SECONDS))
        return True


def _count_tokens(usage: Usage, event: Any) -> None:
    counts = event.get("metadata", {}).get("usage") if isinstance(event, dict) else None
    if counts:
        usage.input_tokens += int(counts.get("inputTokens", 0))
        usage.output_tokens += int(counts.get("outputTokens", 0))


def _forced_rate_limit(candidate: Candidate) -> Exception:
    """The same error a real 429 raises, for `LLM_FORCE_429`."""
    from litellm.exceptions import RateLimitError

    return RateLimitError(
        message="forced by LLM_FORCE_429",
        llm_provider=candidate.provider,
        model=candidate.model_id,
    )
