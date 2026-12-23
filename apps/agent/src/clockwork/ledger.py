"""Token/cost accounting + the daily spend cap.

Every model reply is paid for through `record_usage`. `invoke_model` is one
question to a model, which is what the tools ask; the agent's own replies are
recorded by loop.py, with the step each one makes.
"""

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ValidationError

from . import demo_limit
from .context import current_run_id, current_user_id, next_event_seq
from .db import Conn, connection
from .llm import schema
from .llm.client import Reply
from .models import Role, available, get_model
from .repo import ledger as ledger_repo
from .repo import llm_cache, runs
from .repo import settings as setting_repo
from .retry import call_with_retry


def _cost_usd(reply: Reply) -> float:
    price_in, price_out = reply.candidate.price if reply.candidate else (0.0, 0.0)
    return (reply.input_tokens * price_in + reply.output_tokens * price_out) / 1_000_000


#: For a workspace that has never set one.
DEFAULT_DAILY_CAP_USD = 5.0


def start_of_day() -> datetime:
    """Midnight UTC, when the daily spend starts again. Real time: the demo
    clock does not move money."""
    return datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def spent_today_usd(user_id: str) -> float:
    with connection() as conn:
        return ledger_repo.spent_since(conn, user_id=user_id, since=start_of_day())


def resolve_role(user_id: str, role: Role, run_id: str | None = None) -> Role:
    """Return the role to actually use for this call: `role` unless the
    daily spend cap has been breached, in which case the orchestrator
    silently degrades to the writer's smaller, cheaper model. Writes a
    `decision` agent_event when it degrades, so the guard firing is
    visible in the Run Trace rather than being a silent quality drop."""
    if role is not Role.ORCHESTRATOR:
        return role

    with connection() as conn:
        cap = setting_repo.daily_spend_cap(conn, user_id=user_id)
        spent = ledger_repo.spent_since(conn, user_id=user_id, since=start_of_day())
    cap = DEFAULT_DAILY_CAP_USD if cap is None else cap
    if spent < cap:
        return role

    if run_id:
        from .audit import log_event

        log_event(
            run_id=run_id,
            user_id=user_id,
            seq=next_event_seq() or 0,
            kind="decision",
            rationale=(
                f"Daily spend cap (${cap:.2f}) reached (${spent:.2f} spent today) -- "
                "degrading orchestrator reasoning to the smaller writer model."
            ),
        )
    return Role.WRITER


def record_usage(
    conn: Conn, *, user_id: str, run_id: str | None, role: Role, replies: list[Reply]
) -> float:
    """Write what these replies used to the ledger, a row each, since a
    fallback can split one piece of work across providers. Returns the total
    cost in USD."""
    if not replies:
        return 0.0
    ledger_repo.add(conn, user_id=user_id, run_id=run_id, rows=[
        {
            "role": role.value,
            "provider": reply.candidate.provider if reply.candidate else None,
            "model_id": reply.model_id,
            "requests": 1,
            "input_tokens": reply.input_tokens,
            "output_tokens": reply.output_tokens,
            "cost_usd": _cost_usd(reply),
        }
        for reply in replies
    ])
    return sum(map(_cost_usd, replies))


class StructuredOutputError(RuntimeError):
    """The model didn't return output matching the requested schema."""


@dataclass(frozen=True)
class Answer:
    text: str
    #: An instance of the schema asked for, checked. None if none was.
    structured_output: Any = None

    def __str__(self) -> str:
        return self.text


def model_line(role: Role, replies: list[Reply]) -> str:
    """For the run trace: who answered, and who was asked first and did not."""
    served = ", ".join(dict.fromkeys(reply.model_id for reply in replies))
    passed = "; ".join(dict.fromkeys(name for reply in replies for name in reply.passed_over))
    return f"{role.value} model · {served}" + (f" · passed over {passed}" if passed else "")


# ── answers already paid for ────────────────────────────────────────────

#: A stored answer is used this long, then asked for again.
CACHE_DAYS = 7


def _cache_key(role: Role, messages: list[dict], wanted: type[BaseModel]) -> str:
    """Everything that decides the answer but the model, which is checked
    against the role's chain when looked up."""
    asked = [role.value, messages, wanted.model_json_schema()]
    return hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()


def _cached(user_id: str, run_id: str | None, role: Role, key: str,
            wanted: type[BaseModel]) -> Answer | None:
    with connection() as conn:
        found = llm_cache.find(
            conn, user_id=user_id, key=key,
            model_ids=[c.model_id for c in available(role)], max_age_days=CACHE_DAYS,
        )
        if found is None:
            return None
        answer = Answer("", wanted.model_validate(found["answer"]))
        seq = next_event_seq()
        if run_id and seq is not None:
            runs.log_event(
                conn, run_id=run_id, user_id=user_id, seq=seq, kind="model_call",
                tool_name=wanted.__name__, payload={},
                rationale=f"{role.value} model · cached {found['model_id']}",
                latency_ms=0, input_tokens=0, output_tokens=0, cost_usd=0,
            )
    return answer


def _ask(model: Any, messages: list[dict], replies: list[Reply]) -> Answer:
    reply = call_with_retry(lambda: model.complete(messages))
    replies.append(reply)
    return Answer(reply.text)


def _ask_for(
    wanted: type[BaseModel], model: Any, messages: list[dict], replies: list[Reply]
) -> Answer:
    """An answer in the shape of `wanted`, asked for as the arguments of a
    tool the model must call. One that does not fit is sent back once with
    what is wrong with it."""
    name = wanted.__name__
    tool = schema.function(name, wanted.__doc__ or name, wanted)
    problem = ""
    for _ in range(2):
        reply = call_with_retry(lambda: model.complete(
            messages, tools=[tool], tool_choice={"type": "function", "function": {"name": name}}
        ))
        replies.append(reply)
        written = reply.tool_calls[0]["function"].get("arguments") if reply.tool_calls else reply.text
        try:
            given = schema.without_nulls(json.loads(written or ""))
            return Answer(reply.text, wanted.model_validate(given))
        except ValidationError as exc:
            problem = schema.problems(exc)
        except ValueError:
            problem = "that is not valid JSON"
        # As plain messages, not as a tool call and its result: what was wrong
        # may be the call itself, and a provider would refuse to read it back.
        messages = [
            *messages,
            {"role": "assistant", "content": written or "(nothing)"},
            {"role": "user", "content": f"That does not fit {name}: {problem}. Call it again."},
        ]
    raise StructuredOutputError(f"the model's {name} was not usable: {problem}")


def invoke_model(
    role: Role,
    prompt: str,
    *,
    structured_output_model: type[BaseModel] | None = None,
    system_prompt: str | None = None,
    cache: bool = False,
) -> Answer:
    """Ask one question under the given role, honouring the daily spend cap
    (orchestrator only) and recording usage to the ledger. This is the only
    path tools should use to call a model -- never `get_model` directly.

    With `cache`, for a question that only reads and has a schema: asked
    before in this workspace, it is answered without a model."""
    user_id = current_user_id()
    run_id = current_run_id()

    resolved_role = resolve_role(user_id, role, run_id=run_id)
    model = demo_limit.limited(get_model(resolved_role), user_id)
    messages = [{"role": "system", "content": system_prompt}] if system_prompt else []
    messages.append({"role": "user", "content": prompt})

    key = None
    if cache and structured_output_model is not None:
        key = _cache_key(resolved_role, messages, structured_output_model)
        if stored := _cached(user_id, run_id, resolved_role, key, structured_output_model):
            return stored

    started = time.monotonic()
    replies: list[Reply] = []
    try:
        if structured_output_model is None:
            return _ask(model, messages, replies)
        answer = _ask_for(structured_output_model, model, messages, replies)
        if key is not None:
            with connection() as conn:
                llm_cache.store(
                    conn, user_id=user_id, key=key, model_id=replies[-1].model_id,
                    answer=answer.structured_output.model_dump(mode="json"),
                )
        return answer
    finally:
        # Also when the answer was no use: the tokens were spent all the same,
        # and the ledger and the trace should both say so.
        if replies:
            with connection() as conn:
                cost = record_usage(
                    conn, user_id=user_id, run_id=run_id, role=resolved_role, replies=replies
                )
                seq = next_event_seq()
                if run_id and seq is not None:
                    runs.log_event(
                        conn, run_id=run_id, user_id=user_id, seq=seq, kind="model_call",
                        tool_name=(
                            structured_output_model.__name__ if structured_output_model else None
                        ),
                        payload={}, rationale=model_line(resolved_role, replies),
                        latency_ms=int((time.monotonic() - started) * 1000),
                        input_tokens=sum(reply.input_tokens for reply in replies),
                        output_tokens=sum(reply.output_tokens for reply in replies),
                        cost_usd=cost,
                    )
