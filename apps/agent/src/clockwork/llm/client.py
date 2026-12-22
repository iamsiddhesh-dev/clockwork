"""One request to one provider's chat completions endpoint.

The whole reply at once, not a stream. Nothing reads a model's reply as it is
written: the work runs in a job, and the screen follows the job. Without a
stream there is no half-finished reply, so a call that fails can always go to
the next provider.
"""

import copy
import json
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import httpx

from .errors import Kind, ProviderError
from .providers import BASE_URLS, Candidate, api_key

REQUEST_TIMEOUT_SECONDS = 90
#: Used when a refusal does not say how long to wait.
DEFAULT_WAIT_SECONDS = 60.0

#: Gemini 3 refuses a tool call in the transcript without the signature it
#: came with, and a call another model made never had one. This value, from
#: Google's documentation, says so.
NO_SIGNATURE = "skip_thought_signature_validator"


@dataclass(frozen=True)
class Reply:
    text: str
    tool_calls: list[dict[str, Any]]
    finish_reason: str
    input_tokens: int
    output_tokens: int
    #: What the provider said is left, by metric (db/019_llm_capacity.sql).
    observed: dict[str, dict[str, float]] = field(default_factory=dict)
    #: Who wrote it. The router fills this in.
    candidate: Candidate | None = None
    #: The candidates ahead of it that did not, each with why. The router's too.
    passed_over: tuple[str, ...] = ()

    @property
    def model_id(self) -> str:
        return self.candidate.model_id if self.candidate else "unknown"


@lru_cache(maxsize=1)
def _http() -> httpx.Client:
    return httpx.Client(
        transport=httpx.HTTPTransport(retries=1),  # connecting only
        timeout=httpx.Timeout(REQUEST_TIMEOUT_SECONDS, connect=10),
    )


def send(
    candidate: Candidate,
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    tool_choice: Any = None,
    params: dict[str, Any] | None = None,
    http: httpx.Client | None = None,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
) -> Reply:
    """The provider's reply, or `ProviderError`."""
    body = {"model": candidate.model, "messages": _for_provider(candidate, messages), **(params or {})}
    if tools:
        body["tools"] = tools
        if tool_choice:
            body["tool_choice"] = tool_choice
    deadline = time.monotonic() + timeout
    received = bytearray()
    try:
        with (http or _http()).stream(
            "POST",
            f"{BASE_URLS[candidate.provider]}/chat/completions",
            headers={"Authorization": f"Bearer {api_key(candidate.provider)}"},
            json=body,
        ) as response:
            # httpx times out a silence, not the whole reply, and a provider
            # may send blank lines to keep a slow one open.
            for chunk in response.iter_bytes():
                received += chunk
                if time.monotonic() > deadline:
                    raise httpx.ReadTimeout("the reply took too long")
    except httpx.TimeoutException as exc:
        raise ProviderError(f"{candidate.model_id}: no reply in time", kind="timeout") from exc
    except httpx.TransportError as exc:
        raise ProviderError(f"{candidate.model_id}: {exc!r}", kind="down") from exc

    text = received.decode("utf-8", errors="replace")
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, list) and data:
        data = data[0]  # how gemini sends an error
    if not isinstance(data, dict):
        data = {}
    failure = data.get("error")
    if response.status_code != 200 or failure:
        raise _refusal(candidate, response, failure if isinstance(failure, dict) else {}, text)
    try:
        return _reply(data, _stated(candidate, response, {}, text))
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ProviderError(
            f"{candidate.model_id}: not a chat completion: {text[:300]}", kind="down"
        ) from exc


def _for_provider(candidate: Candidate, messages: list[dict]) -> list[dict]:
    messages = copy.deepcopy(messages)
    for message in messages:
        calls = message.get("tool_calls") or []
        if candidate.provider != "gemini":
            for call in calls:
                call.pop("extra_content", None)
        elif calls and "extra_content" not in calls[0]:
            # Of several calls made at once, only the first carries one.
            calls[0]["extra_content"] = {"google": {"thought_signature": NO_SIGNATURE}}
    return messages


def _reply(data: dict, observed: dict) -> Reply:
    choice = data["choices"][0]
    if choice.get("error") or choice.get("finish_reason") == "error":
        raise KeyError("error")
    usage = data.get("usage") or {}
    message = choice["message"]
    return Reply(
        text=message.get("content") or "",
        tool_calls=message.get("tool_calls") or [],
        finish_reason=choice.get("finish_reason") or "stop",
        input_tokens=int(usage.get("prompt_tokens") or 0),
        output_tokens=int(usage.get("completion_tokens") or 0),
        observed=observed,
    )


# ── what a refusal means ────────────────────────────────────────────────


def _refusal(candidate: Candidate, response: httpx.Response, error: dict, text: str) -> ProviderError:
    status = response.status_code
    if status == 200:  # openrouter: it failed after the headers were sent
        code = error.get("code")
        status = code if isinstance(code, int) else 502
    kind: Kind
    if status == 429:
        kind = "limited"
    elif status == 413:
        # Groq calls this `rate_limit_exceeded` and sends a Retry-After, but
        # it means the request alone is over the limit. Waiting cannot help.
        kind = "too_large"
    elif status in (401, 402, 403, 404) or (status == 400 and "api key" in text.lower()):
        kind = "unusable"  # the 400 is how gemini answers a bad key
    elif status >= 500 or status == 408:
        kind = "down"
    else:
        kind = "rejected"
    return ProviderError(
        # The code first: retry.is_tool_use_failure looks for one, and the
        # message may be long.
        f"{candidate.model_id}: {status} {error.get('code', '')} {error.get('message') or text}"[:600],
        kind=kind,
        retry_after=_retry_after(response, text) if kind == "limited" else 0.0,
        observed=_stated(candidate, response, error, text),
    )


# Gemini states the wait in the error body rather than in a header.
_RETRY_DELAY = re.compile(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"')


def _retry_after(response: httpx.Response, text: str) -> float:
    try:
        return max(0.0, float(response.headers["retry-after"]))
    except (KeyError, ValueError):
        pass
    if stated := _RETRY_DELAY.search(text):
        return float(stated.group(1))
    # Openrouter's own limits: when it resets, in milliseconds since 1970.
    try:
        wait = float(response.headers["x-ratelimit-reset"]) / 1000 - time.time()
    except (KeyError, ValueError):
        return DEFAULT_WAIT_SECONDS
    return wait if 0 < wait < 2 * 86400 else DEFAULT_WAIT_SECONDS


# ── what a provider says is left ────────────────────────────────────────

# "... on tokens per day (TPD): Limit 200000, Used 199500, Requested 900."
_GROQ_LIMIT = re.compile(r"\((RPM|RPD|TPM|TPD)\): Limit (\d+), Used (\d+)")
_GROQ_METRIC = {
    "RPM": "requests_minute", "RPD": "requests_day", "TPM": "tokens_minute", "TPD": "tokens_day",
}
# Its headers count requests for the day and tokens for the minute.
_GROQ_HEADERS = {"requests": "requests_day", "tokens": "tokens_minute"}


def _stated(candidate: Candidate, response: httpx.Response, error: dict, text: str) -> dict:
    """Limits the provider named, and what is left of each."""
    if candidate.provider == "groq":
        return _groq_stated(response.headers, text if error else "")
    if candidate.provider == "gemini":
        return _gemini_stated(error)
    return {}


def _groq_stated(headers: httpx.Headers, text: str) -> dict:
    found = {}
    for word, metric in _GROQ_HEADERS.items():
        try:
            found[metric] = {
                "capacity": float(headers[f"x-ratelimit-limit-{word}"]),
                "remaining": float(headers[f"x-ratelimit-remaining-{word}"]),
            }
        except (KeyError, ValueError):
            pass
    for name, limit, used in _GROQ_LIMIT.findall(text):
        found[_GROQ_METRIC[name]] = {
            "capacity": float(limit), "remaining": max(0.0, float(limit) - float(used)),
        }
    return found


def _gemini_stated(error: dict) -> dict:
    """Gemini says nothing until it refuses, and then names the quota. The
    wait it gives is short even when the day's quota is what ran out."""
    found = {}
    for detail in error.get("details") or []:
        for violation in detail.get("violations") or []:
            quota, value = violation.get("quotaId", ""), violation.get("quotaValue")
            period = "day" if "PerDay" in quota else "minute" if "PerMinute" in quota else None
            if period and value:
                unit = "tokens" if "token" in quota.lower() else "requests"
                found[f"{unit}_{period}"] = {"capacity": float(value), "remaining": 0.0}
    return found
