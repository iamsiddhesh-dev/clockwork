"""Today: what needs the freelancer, most overdue first, then what is
happening by itself and what is next. See repo/today.py for what counts."""

from . import mailbox
from .clock import now as clock_now
from .db import connection
from .repo import mailboxes
from .repo import today as repo

UPCOMING = 6


def today(user_id: str) -> dict:
    with connection() as conn:
        now = clock_now(user_id, conn)
        start = repo.beginnings(conn, user_id=user_id)
        box = None
        if not start["started"]:
            box = mailboxes.get(conn, user_id=user_id)
        return {
            "now": now.isoformat(),
            "needs": repo.needs(conn, user_id=user_id, now=now),
            "working": repo.working(conn, user_id=user_id),
            "upcoming": repo.coming_up(conn, user_id=user_id, limit=UPCOMING),
            # Only until there is anyone to write to.
            "first_day": None if start["started"] else {
                "leads": start["leads"],
                "strong": start["strong"],
                "mailbox_available": mailbox.available(),
                "mailbox_connected": box is not None,
            },
        }
