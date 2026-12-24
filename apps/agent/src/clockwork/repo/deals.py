"""Deals: what a conversation might turn into."""

from ..db import Conn
from . import one, page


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


def get(conn: Conn, deal_id: str, *, user_id: str) -> dict | None:
    return conn.execute(
        "select * from deal where id = %s and user_id = %s", [deal_id, user_id]
    ).fetchone()


def on_thread(conn: Conn, thread_id: str, *, user_id: str) -> dict | None:
    return conn.execute(
        "select * from deal where thread_id = %s and user_id = %s limit 1", [thread_id, user_id]
    ).fetchone()


def closed(conn: Conn, *, user_id: str) -> list[dict]:
    """Won and lost work, for grounding a draft in what happened before."""
    return conn.execute(
        """
        select id, intent, stage, estimated_value from deal
        where user_id = %s and stage in ('won', 'lost') order by updated_at desc, id
        """,
        [user_id],
    ).fetchall()


def recently_updated(
    conn: Conn, *, user_id: str, limit: int, offset: int
) -> tuple[list[dict], int]:
    return page(
        conn,
        table="deal",
        where="user_id = %(user_id)s",
        order_by="updated_at desc, id",
        params={"user_id": user_id},
        limit=limit,
        offset=offset,
    )


def qualify(
    conn: Conn,
    deal_id: str,
    *,
    user_id: str,
    score: str,
    rationale: str,
    estimated_value: float | None,
    intent: str,
) -> None:
    """Record a lead score. Only a new deal moves to qualified, and an intent
    already written down is kept, and so is a value once there was a quote:
    that is its total, and this is a guess. All are decided by the row as it is
    now, not as it was before the model call."""
    one(
        conn,
        """
        update deal
        set score = %(score)s, score_rationale = %(rationale)s,
            estimated_value = case when stage in ('new', 'qualified')
                then %(estimated_value)s else estimated_value end,
            stage = case when stage = 'new' then 'qualified' else stage end,
            intent = coalesce(nullif(intent, ''), %(intent)s), updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {
            "id": deal_id, "user_id": user_id, "score": score, "rationale": rationale,
            "estimated_value": estimated_value, "intent": intent,
        },
        what="deal", row_id=deal_id,
    )
