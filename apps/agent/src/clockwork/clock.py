"""The virtual clock -- the only source of truth for 'now' anywhere in
Clockwork.

Every time read in the entire codebase must go through `now()`. If even one
module calls `datetime.now()` directly, the time-travel demo breaks silently
and it will not be obvious under deadline pressure. CI/lint should grep for
`datetime.now(` outside this file and fail the build.

Offset is stored per-user in `app_setting.clock_offset_seconds` so the demo
control ("Advance 5 days") only affects the demo workspace, never wall-clock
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
