"""Agent runs and the events inside them."""

from psycopg.types.json import Jsonb

from ..db import Conn
from . import one, page

#: Every model call of the run: the orchestrator's own and each tool's.
_RUN_COST = """
    (select coalesce(sum(cost_usd), 0) from token_ledger
     where run_id = %(id)s and user_id = %(user_id)s)
"""


def start(
    conn: Conn,
    *,
    user_id: str,
    trigger_type: str,
    trigger_ref: str | None,
    job_id: str | None = None,
    run_id: str | None = None,
    outcome: str | None = None,
) -> str:
    """Open a run. `run_id` is for a caller that already gave the id away
    (to the job that will carry the run on)."""
    row = conn.execute(
        """
        insert into agent_run (id, user_id, trigger_type, trigger_ref, status, job_id, outcome)
        values (coalesce(%s::uuid, gen_random_uuid()), %s, %s, %s, 'running', %s, %s) returning id
        """,
        [run_id, user_id, trigger_type, trigger_ref, job_id, outcome],
    ).fetchone()
    assert row is not None
    return row["id"]


def limit_to_thread(conn: Conn, run_id: str, thread_id: str, *, user_id: str) -> None:
    """The run may act on this conversation and no other (tools/conversation.py)."""
    one(
        conn,
        """
        update agent_run set limited_to_thread = %(thread)s
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": run_id, "user_id": user_id, "thread": thread_id},
        what="run", row_id=run_id,
    )


def mark_read_email(conn: Conn, run_id: str, *, user_id: str) -> None:
    conn.execute(
        "update agent_run set read_email = true where id = %s and user_id = %s and not read_email",
        [run_id, user_id],
    )


def of_job(conn: Conn, job_id: str, *, user_id: str) -> str | None:
    """The run this job carries on."""
    row = conn.execute(
        "select id from agent_run where job_id = %s and user_id = %s", [job_id, user_id]
    ).fetchone()
    return row["id"] if row else None


def say(conn: Conn, run_id: str, *, user_id: str, outcome: str) -> None:
    """What the run has come to so far, while it goes on."""
    conn.execute(
        "update agent_run set outcome = %s where id = %s and user_id = %s",
        [outcome, run_id, user_id],
    )


def hand_on(conn: Conn, run_id: str, *, user_id: str, job_id: str) -> None:
    """Another job carries this run on from here."""
    one(
        conn,
        """
        update agent_run set job_id = %(job_id)s
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": run_id, "user_id": user_id, "job_id": job_id},
        what="run", row_id=run_id,
    )


def reopen(conn: Conn, run_id: str, *, user_id: str) -> None:
    """A failed run whose job is being tried again."""
    conn.execute(
        """
        update agent_run set status = 'running', completed_at = null, error = null
        where id = %s and user_id = %s and status = 'failed'
        """,
        [run_id, user_id],
    )


def complete(conn: Conn, run_id: str, *, user_id: str, outcome: str | None) -> float:
    """Close the run with its total cost, which is returned. Without an
    outcome it keeps the one it has."""
    return one(
        conn,
        f"""
        update agent_run
        set status = 'completed', completed_at = now(), error = null,
            outcome = coalesce(%(outcome)s::text, outcome),
            total_cost_usd = {_RUN_COST}
        where id = %(id)s and user_id = %(user_id)s returning total_cost_usd
        """,
        {"id": run_id, "user_id": user_id, "outcome": outcome},
        what="run", row_id=run_id,
    )["total_cost_usd"]


def fail(
    conn: Conn, run_id: str, *, user_id: str, error: str, outcome: str | None = None
) -> None:
    one(
        conn,
        f"""
        update agent_run
        set status = 'failed', completed_at = now(), error = %(error)s,
            outcome = coalesce(%(outcome)s::text, outcome), total_cost_usd = {_RUN_COST}
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": run_id, "user_id": user_id, "error": error, "outcome": outcome},
        what="run", row_id=run_id,
    )


def get(conn: Conn, run_id: str, *, user_id: str) -> dict | None:
    return conn.execute(
        "select * from agent_run where id = %s and user_id = %s", [run_id, user_id]
    ).fetchone()


def newest_first(conn: Conn, *, user_id: str, limit: int, offset: int) -> tuple[list[dict], int]:
    return page(
        conn,
        table="agent_run",
        where="user_id = %(user_id)s",
        order_by="started_at desc, id",
        params={"user_id": user_id},
        limit=limit,
        offset=offset,
    )


def log_event(
    conn: Conn,
    *,
    user_id: str,
    run_id: str,
    seq: int,
    kind: str,
    tool_name: str | None,
    payload: dict,
    rationale: str | None,
    latency_ms: int | None,
    input_tokens: int | None,
    output_tokens: int | None,
    cost_usd: float | None,
) -> None:
    conn.execute(
        """
        insert into agent_event
            (run_id, user_id, seq, kind, tool_name, payload, rationale, latency_ms,
             input_tokens, output_tokens, cost_usd)
        values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        [
            run_id, user_id, seq, kind, tool_name, Jsonb(payload), rationale, latency_ms,
            input_tokens, output_tokens, cost_usd,
        ],
    )


def events(conn: Conn, run_id: str, *, user_id: str) -> list[dict]:
    return conn.execute(
        "select * from agent_event where run_id = %s and user_id = %s order by seq",
        [run_id, user_id],
    ).fetchall()
