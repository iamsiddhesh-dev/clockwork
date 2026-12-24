"""A client is a conversation and whatever has come of it. This says where each
one stands, in one word the pages can put into words.

What needs the freelancer is Today's answer (repo/today.py), so the two can
never disagree. The rest is read off the work itself.
"""

from datetime import datetime

from .clock import now as clock_now
from .db import Conn, connection
from .repo import lists
from .repo import today as today_repo

#: More than any freelancer has; the page is not paged.
MOST = 500

#: When one client is waiting on several things, the one that is said.
_FIRST = ("undelivered", "letter", "spam", "answer", "late", "to_invoice")


def _needs(conn: Conn, user_id: str, now: datetime) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for need in today_repo.needs(conn, user_id=user_id, now=now, limit=MOST * 4):
        if need["thread_id"] is None or need["kind"] not in _FIRST:
            continue
        held = found.get(need["thread_id"])
        if held is None or _FIRST.index(need["kind"]) < _FIRST.index(held["kind"]):
            found[need["thread_id"]] = need
    return found


def _state(row: dict, need: dict | None) -> str:
    if need and need["kind"] in ("undelivered", "letter", "spam"):
        return need["kind"]
    if row["sending_status"]:
        return "sending"
    if row["writing"]:
        return "writing"
    if need:
        return need["kind"]
    if row["unread"]:
        return "answer"
    if row["invoice_status"] == "sent":
        return "owing"
    if row["invoice_status"] == "paid":
        return "paid"
    if row["stage"] == "lost":
        return "lost"
    if row["quote_status"] == "sent":
        return "quoted"
    return "waiting" if row["last_direction"] else "new"


def _shown(row: dict, need: dict | None) -> dict:
    state = _state(row, need)
    if row["invoice_number"]:
        amount, currency = row["invoice_amount"], row["invoice_currency"]
    elif row["quote_status"]:
        amount, currency = row["quote_total"], row["quote_currency"]
    else:
        amount, currency = row["estimated_value"], None
    action = count = None
    if need and state in ("letter", "undelivered"):
        action, count = need["action_type"], need["count"]
    elif state == "sending":
        action = row["sending_action"]
    return {
        "id": row["id"],
        "name": row["name"],
        "state": state,
        "action_type": action,
        "count": count,
        "about": row["invoice_number"] or row["intent"],
        "amount": amount,
        "currency": currency,
        "due_at": row["due_at"],
        "at": row["at"],
    }


def listed(user_id: str) -> dict:
    with connection() as conn:
        now = clock_now(user_id, conn)
        needs = _needs(conn, user_id, now)
        rows = lists.conversations(conn, user_id=user_id, limit=MOST)
    return {
        "now": now.isoformat(),
        "rows": [_shown(row, needs.get(row["id"])) for row in rows],
    }


def one(conn: Conn, thread_id: str, *, user_id: str, now: datetime) -> dict | None:
    """One client's line, as the list would say it."""
    rows = lists.conversations(conn, user_id=user_id, limit=1, thread_id=thread_id)
    if not rows:
        return None
    return _shown(rows[0], _needs(conn, user_id, now).get(thread_id))
