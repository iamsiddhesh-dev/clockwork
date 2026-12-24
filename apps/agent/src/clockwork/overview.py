"""What the app's frame shows on every page, read from the same rows the agent
writes to."""

from datetime import datetime, timedelta

from .clock import now as clock_now
from .db import Conn, connection
from .ledger import DEFAULT_DAILY_CAP_USD, start_of_day
from .repo import dashboard, tasks, today

# The clock across the top shows a week either side of now, and at most this
# many marks of each kind.
BAND_DAYS = 7
BAND_MARKS = 8


def _status(conn: Conn, user_id: str, now: datetime, upcoming: list[dict]) -> dict:
    status = dashboard.status(conn, user_id=user_id, day_start=start_of_day())
    cap = status["daily_cap"]
    next_task = upcoming[0] if upcoming else None
    return {
        "now": now.isoformat(),
        "pending_approvals": status["pending_approvals"],
        "sending": status["sending"],
        "running": status["running"],
        "spent_today_usd": round(status["spent_today"], 4),
        "daily_cap_usd": DEFAULT_DAILY_CAP_USD if cap is None else cap,
        "next_task": (
            {
                "kind": next_task["kind"],
                "due_at": next_task["due_at"],
                "reason": (next_task.get("payload") or {}).get("reason"),
            }
            if next_task
            else None
        ),
        "pending_tasks": status["pending_tasks"],
        "name": status["name"],
        # connected, lapsed, or none for no mailbox
        "mailbox": status["mailbox"],
    }


def summary(user_id: str) -> dict:
    """What the app's frame shows on every page: the counts beside the pages'
    names, spend against the cap, and the marks on the clock."""
    with connection() as conn:
        now = clock_now(user_id, conn)
        upcoming = tasks.upcoming(conn, user_id=user_id, limit=1)
        week = timedelta(days=BAND_DAYS)
        return (
            _status(conn, user_id, now, upcoming)
            | today.counts(conn, user_id=user_id, now=now)
            | {
                "moments": today.moments(
                    conn, user_id=user_id, now=now, since=now - week, until=now + week,
                    limit=BAND_MARKS,
                )
            }
        )
