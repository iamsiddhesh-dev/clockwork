"""The run trace a person reads: a row in `agent_event` for each model call,
tool call and decision. For one that belongs in a transaction with something
else, call `repo.runs.log_event` with that transaction.
"""

from .db import connection
from .repo import runs


def log_event(
    *,
    run_id: str,
    user_id: str,
    kind: str,
    seq: int = 0,
    tool_name: str | None = None,
    payload: dict | None = None,
    rationale: str | None = None,
    latency_ms: int | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cost_usd: float | None = None,
) -> None:
    with connection() as conn:
        runs.log_event(
            conn,
            run_id=run_id,
            user_id=user_id,
            seq=seq,
            kind=kind,
            tool_name=tool_name,
            payload=payload or {},
            rationale=rationale,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
        )
