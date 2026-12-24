"""The virtual clock: what time it is for one workspace.

Whatever a workspace sees or schedules (due dates, check-ins, what is overdue)
reads the time through `now()`. A module that calls `datetime.now()` for one of
those breaks the demo's time travel, and nothing checks for it. Machinery that
belongs to no workspace's calendar uses real time: leases, model allowances,
the day's spend, waits Google asks for, the ops page.

The offset is stored per workspace in `app_setting.clock_offset_seconds`, so
the demo's "Jump ahead" only affects the demo workspace, never wall-clock
reality for anyone else.
"""

from datetime import datetime, timedelta, timezone

from .db import Conn, connection
from .repo import settings as setting_repo


def now(user_id: str, conn: Conn | None = None) -> datetime:
    """The current time for this user, including any demo-clock offset.

    Pass `conn` inside a transaction. Without it this takes a second
    connection from the pool while the first is still held, and enough
    requests doing that at once would leave them all waiting on each other.
    """
    if conn is None:
        with connection() as own:
            offset = setting_repo.clock_offset_seconds(own, user_id=user_id)
    else:
        offset = setting_repo.clock_offset_seconds(conn, user_id=user_id)
    return datetime.now(timezone.utc) + timedelta(seconds=offset)


def advance(user_id: str, days: float) -> datetime:
    """Demo control: push this user's virtual clock forward by `days` and
    return the new current time."""
    with connection() as conn:
        setting_repo.advance_clock(conn, user_id=user_id, seconds=int(days * 86400))
        return now(user_id, conn)


def reset(user_id: str) -> datetime:
    """Demo control: zero the offset back to real time."""
    with connection() as conn:
        setting_repo.reset_clock(conn, user_id=user_id)
        return now(user_id, conn)
