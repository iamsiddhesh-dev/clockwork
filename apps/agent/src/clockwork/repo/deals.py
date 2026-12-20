"""Deals: what a conversation might turn into."""

from ..db import Conn
from . import one


def create(
    conn: Conn, *, user_id: str, thread_id: str, source: str, intent: str | None = None
) -> str:
    row = conn.execute(
        """
        insert into deal (user_id, thread_id, stage, source, intent)
        values (%s, %s, 'new', %s, %s) returning id
        """,
        [user_id, thread_id, source, intent],
    ).fetchone()
    assert row is not None
    return row["id"]


def for_thread(conn: Conn, thread_id: str, *, user_id: str) -> str | None:
    row = conn.execute(
        "select id from deal where thread_id = %s and user_id = %s limit 1", [thread_id, user_id]
    ).fetchone()
    return row["id"] if row else None


def lock(conn: Conn, deal_id: str, *, user_id: str) -> dict:
    return one(
        conn,
        "select * from deal where id = %(id)s and user_id = %(user_id)s for update",
        {"id": deal_id, "user_id": user_id},
        what="deal", row_id=deal_id,
    )


def set_stage(conn: Conn, deal_id: str, *, user_id: str, stage: str) -> None:
    one(
        conn,
        """
        update deal set stage = %(stage)s, updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": deal_id, "user_id": user_id, "stage": stage},
        what="deal", row_id=deal_id,
    )


def mark_quoted(conn: Conn, deal_id: str, *, user_id: str, total: float | None) -> None:
    one(
        conn,
        """
        update deal set stage = 'quoted', estimated_value = %(total)s, updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": deal_id, "user_id": user_id, "total": total},
        what="deal", row_id=deal_id,
    )
