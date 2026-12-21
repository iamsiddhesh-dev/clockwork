"""Per-workspace settings (`app_setting`)."""

from ..db import Conn


def clock_offset_seconds(conn: Conn, *, user_id: str) -> int:
    row = conn.execute(
        "select clock_offset_seconds from app_setting where user_id = %s", [user_id]
    ).fetchone()
    return int(row["clock_offset_seconds"]) if row else 0


def advance_clock(conn: Conn, *, user_id: str, seconds: int) -> None:
    conn.execute(
        """
        insert into app_setting (user_id, clock_offset_seconds) values (%s, %s)
        on conflict (user_id) do update
        set clock_offset_seconds =
            app_setting.clock_offset_seconds + excluded.clock_offset_seconds
        """,
        [user_id, seconds],
    )


def reset_clock(conn: Conn, *, user_id: str) -> None:
    conn.execute(
        "update app_setting set clock_offset_seconds = 0 where user_id = %s", [user_id]
    )


def daily_spend_cap(conn: Conn, *, user_id: str) -> float | None:
    """None when the workspace has no settings row."""
    row = conn.execute(
        "select daily_spend_cap_usd from app_setting where user_id = %s", [user_id]
    ).fetchone()
    return row["daily_spend_cap_usd"] if row else None
