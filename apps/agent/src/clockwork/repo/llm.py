"""What is left of each model's free allowance (db/019_llm_capacity.sql).

Shared by every workspace and owned by none, so there is no `user_id` here
and the workspace role has no grant. Call as the service, with
`db.connection()`: each function is one statement that commits by itself.
"""

from psycopg.types.json import Jsonb

from ..db import Conn


def reserve(
    conn: Conn, *, budget: str, limits: dict, day_zone: str | None, tokens: int, probe_seconds: int,
    keep: float = 0.0,
) -> dict:
    """Take one request and `tokens`, or nothing, leaving the share `keep` of
    each day's limit behind.
    Returns granted, wait_seconds, reason, probe."""
    row = conn.execute(
        "select * from llm_reserve(%s, %s, %s, %s, %s, p_keep => %s)",
        [budget, Jsonb(limits), day_zone, tokens, probe_seconds, keep],
    ).fetchone()
    assert row is not None
    return row


def forget_idle(conn: Conn, *, prefix: str, hours: int = 24) -> None:
    """Drop budgets named `prefix...` that nothing has asked of for this long.
    Only for allowances that are whole again after a day, so that a missing row
    and a kept one mean the same: the intake form's (intake.py)."""
    conn.execute(
        """
        delete from llm_budget b
        where b.budget like %s and not exists (
            select 1 from llm_bucket k
            where k.budget = b.budget and k.refilled_at > now() - make_interval(hours => %s)
        )
        """,
        [prefix + "%", hours],
    )


def settle(
    conn: Conn,
    *,
    budget: str,
    limits: dict,
    day_zone: str | None,
    requests: int,
    tokens: int,
    observed: dict,
    block_seconds: float,
    failed: bool,
    probe: bool,
    trip: int,
    open_seconds: int,
) -> None:
    """Give back `requests` and `tokens`, and note what the provider said."""
    conn.execute(
        "select llm_settle(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        [
            budget, Jsonb(limits), day_zone, requests, tokens, Jsonb(observed), block_seconds,
            failed, probe, trip, open_seconds,
        ],
    )
