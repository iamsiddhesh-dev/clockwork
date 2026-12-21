"""What model calls used and cost (`token_ledger`)."""

from datetime import datetime

from ..db import Conn

COLUMNS = (
    "role", "provider", "model_id", "requests", "input_tokens", "output_tokens", "cost_usd",
)


def add(conn: Conn, *, user_id: str, run_id: str | None, rows: list[dict]) -> None:
    """One statement however many models answered."""
    marks = "(" + ", ".join(["%s"] * (len(COLUMNS) + 2)) + ")"
    conn.execute(
        f"insert into token_ledger (user_id, run_id, {', '.join(COLUMNS)}) "
        f"values {', '.join([marks] * len(rows))}",
        [value for row in rows for value in (user_id, run_id, *(row[c] for c in COLUMNS))],
    )


def spent_since(conn: Conn, *, user_id: str, since: datetime) -> float:
    row = conn.execute(
        """
        select coalesce(sum(cost_usd), 0) as usd from token_ledger
        where user_id = %s and created_at >= %s
        """,
        [user_id, since],
    ).fetchone()
    assert row is not None
    return row["usd"]
