"""Quotes."""

from psycopg.types.json import Jsonb

from ..db import Conn
from . import one


def create(
    conn: Conn,
    *,
    user_id: str,
    deal_id: str,
    currency: str,
    line_items: list[dict],
    subtotal: float,
    total: float,
    timeline: str,
    assumptions: list[str],
    exclusions: list[str],
    payment_terms: str,
    valid_until: str,
) -> dict:
    row = conn.execute(
        """
        insert into quote
            (user_id, deal_id, currency, line_items, subtotal, total, timeline,
             assumptions, exclusions, payment_terms, valid_until, status)
        values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'draft')
        returning *
        """,
        [
            user_id, deal_id, currency, Jsonb(line_items), subtotal, total, timeline,
            Jsonb(assumptions), Jsonb(exclusions), payment_terms, valid_until,
        ],
    ).fetchone()
    assert row is not None
    return row


def lock(conn: Conn, quote_id: str, *, user_id: str) -> dict:
    return one(
        conn,
        "select * from quote where id = %(id)s and user_id = %(user_id)s for update",
        {"id": quote_id, "user_id": user_id},
        what="quote", row_id=quote_id,
    )


def open_for_deal(conn: Conn, deal_id: str, *, user_id: str) -> dict | None:
    """A quote on this deal that nobody has decided on yet."""
    return conn.execute(
        """
        select id, status from quote
        where deal_id = %s and user_id = %s and status in ('draft', 'sent') limit 1
        """,
        [deal_id, user_id],
    ).fetchone()


def void_draft(conn: Conn, quote_id: str, *, user_id: str) -> None:
    """Close a quote that will never be sent. One already sent or decided on
    is left as it is."""
    conn.execute(
        """
        update quote set status = 'void', updated_at = now()
        where id = %s and user_id = %s and status = 'draft'
        """,
        [quote_id, user_id],
    )


def reopen_draft(conn: Conn, quote_id: str, *, user_id: str) -> None:
    """Undo `void_draft`."""
    conn.execute(
        """
        update quote set status = 'draft', updated_at = now()
        where id = %s and user_id = %s and status = 'void'
        """,
        [quote_id, user_id],
    )


def mark_sent(conn: Conn, quote_id: str, *, user_id: str) -> None:
    one(
        conn,
        """
        update quote set status = 'sent', sent_at = now(), updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": quote_id, "user_id": user_id},
        what="quote", row_id=quote_id,
    )


def decide(conn: Conn, quote_id: str, *, user_id: str, status: str) -> dict:
    return one(
        conn,
        """
        update quote set status = %(status)s, decided_at = now(), updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning *
        """,
        {"id": quote_id, "user_id": user_id, "status": status},
        what="quote", row_id=quote_id,
    )


def newest_first(conn: Conn, *, user_id: str) -> list[dict]:
    return conn.execute(
        "select * from quote where user_id = %s order by created_at desc, id", [user_id]
    ).fetchall()


def status_of(conn: Conn, quote_id: str, *, user_id: str) -> str | None:
    row = conn.execute(
        "select status from quote where id = %s and user_id = %s", [quote_id, user_id]
    ).fetchone()
    return row["status"] if row else None


def thread_of(conn: Conn, quote_id: str, *, user_id: str) -> str | None:
    """The conversation a quote belongs to, by way of its deal."""
    row = conn.execute(
        """
        select d.thread_id from quote q
        join deal d on d.id = q.deal_id and d.user_id = q.user_id
        where q.id = %s and q.user_id = %s
        """,
        [quote_id, user_id],
    ).fetchone()
    return row["thread_id"] if row else None
