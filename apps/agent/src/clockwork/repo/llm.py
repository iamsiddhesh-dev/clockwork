"""What is left of each model's free allowance (db/019_llm_capacity.sql).

Shared by every workspace and owned by none, so there is no `user_id` here
and the workspace role has no grant. Call as the service, with
`db.connection()`: each function is one statement that commits by itself.
"""

from psycopg.types.json import Jsonb

from ..db import Conn

#: One more of `name` for `label` this hour (db/025). A CTE, so that it costs
#: no round trip of its own.
_COUNT = """insert into ops_tally as t (hour, name, label, n)
  {source}
  on conflict (hour, name, label) do update set n = t.n + 1"""


def reserve(
    conn: Conn, *, budget: str, limits: dict, day_zone: str | None, tokens: int, probe_seconds: int,
    keep: float = 0.0, refusal: str | None = None,
) -> dict:
    """Take one request and `tokens`, or nothing, leaving the share `keep` of
    each day's limit behind. With `refusal`, being refused is counted under
    that name.
    Returns granted, wait_seconds, reason, probe."""
    ask = "select * from llm_reserve(%s, %s, %s, %s, %s, p_keep => %s)"
    params = [budget, Jsonb(limits), day_zone, tokens, probe_seconds, keep]
    if refusal is not None:
        count = _COUNT.format(
            source="select date_trunc('hour', now()), %s, %s, 1 from asked where not granted"
        )
        ask = f"with asked as materialized ({ask}), counted as ({count}) select * from asked"
        params += [refusal, budget]
    row = conn.execute(ask, params).fetchone()
    assert row is not None
    return row


def give_back(conn: Conn, *, budget: str, limits: dict) -> None:
    """Return one request to an allowance of our own (demo_limit.py)."""
    conn.execute(
        "select llm_settle(%s, %s, null, 1, 0, '{}', 0, false, false, 1, 0)",
        [budget, Jsonb(limits)],
    )


def day_spent(conn: Conn, *, budgets: list[str]) -> bool:
    """Whether any of these has no request left in its day, without taking one.
    For allowances that refill through the day."""
    row = conn.execute(
        """
        select exists (
            select 1 from llm_bucket
            where budget = any(%s) and metric = 'requests_day'
              and remaining + capacity * extract(epoch from now() - refilled_at) / 86400 < 1
        ) as spent
        """,
        [budgets],
    ).fetchone()
    assert row is not None
    return row["spent"]


def forget_idle(conn: Conn, *, prefix: str, hours: int = 24) -> None:
    """Drop budgets named `prefix...` that nothing has asked of for this long.
    Only for allowances that are whole again after a day, so that a missing row
    and a kept one mean the same: the intake form's (intake.py) and a demo
    workspace's (demo_limit.py)."""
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
    outcome: str,
) -> None:
    """Give back `requests` and `tokens`, note what the provider said, and
    count what came of the call under `outcome`."""
    count = _COUNT.format(source="values (date_trunc('hour', now()), %s, %s, 1)")
    conn.execute(
        f"with counted as ({count}) "
        "select llm_settle(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        [
            outcome, budget,
            budget, Jsonb(limits), day_zone, requests, tokens, Jsonb(observed), block_seconds,
            failed, probe, trip, open_seconds,
        ],
    )
