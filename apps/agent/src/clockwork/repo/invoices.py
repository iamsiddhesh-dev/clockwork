"""Invoices."""

from psycopg.types.json import Jsonb

from ..db import Conn
from . import one


def create(
    conn: Conn,
    *,
    user_id: str,
    deal_id: str,
    quote_id: str,
    number: str,
    currency: str,
    amount: float,
    line_items: list[dict],
    payment_terms: str | None,
    due_at: str,
) -> dict:
    row = conn.execute(
        """
        insert into invoice
            (user_id, deal_id, quote_id, number, currency, amount, line_items,
             payment_terms, due_at, status)
        values (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'draft')
        returning *
        """,
        [
            user_id, deal_id, quote_id, number, currency, amount, Jsonb(line_items),
            payment_terms, due_at,
        ],
    ).fetchone()
    assert row is not None
    return row


def lock(conn: Conn, invoice_id: str, *, user_id: str) -> dict:
    return one(
        conn,
        "select * from invoice where id = %(id)s and user_id = %(user_id)s for update",
        {"id": invoice_id, "user_id": user_id},
        what="invoice", row_id=invoice_id,
    )


def live_for_quote(conn: Conn, quote_id: str, *, user_id: str) -> dict | None:
    """An invoice already raised for this quote and not voided."""
    return conn.execute(
        """
        select id, number, status from invoice
        where quote_id = %s and user_id = %s and status <> 'void' limit 1
        """,
        [quote_id, user_id],
    ).fetchone()


def numbers(conn: Conn, *, user_id: str) -> list[dict]:
    return conn.execute("select number from invoice where user_id = %s", [user_id]).fetchall()


def void_draft(conn: Conn, invoice_id: str, *, user_id: str) -> None:
    """Close an invoice that will never be sent. Its number stays taken."""
    conn.execute(
        """
        update invoice set status = 'void', updated_at = now()
        where id = %s and user_id = %s and status = 'draft'
        """,
        [invoice_id, user_id],
    )


def reopen_draft(conn: Conn, invoice_id: str, *, user_id: str) -> None:
    """Undo `void_draft`."""
    conn.execute(
        """
        update invoice set status = 'draft', updated_at = now()
        where id = %s and user_id = %s and status = 'void'
        """,
        [invoice_id, user_id],
    )


def mark_sent(conn: Conn, invoice_id: str, *, user_id: str) -> dict:
    return one(
        conn,
        """
        update invoice set status = 'sent', issued_at = now(), updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning *
        """,
        {"id": invoice_id, "user_id": user_id},
        what="invoice", row_id=invoice_id,
    )


def mark_paid(conn: Conn, invoice_id: str, *, user_id: str) -> dict:
    return one(
        conn,
        """
        update invoice set status = 'paid', paid_at = now(), updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning *
        """,
        {"id": invoice_id, "user_id": user_id},
        what="invoice", row_id=invoice_id,
    )


def record_chase(conn: Conn, invoice_id: str, *, user_id: str) -> None:
    one(
        conn,
        """
        update invoice
        set chase_count = chase_count + 1, last_chased_at = now(), updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": invoice_id, "user_id": user_id},
        what="invoice", row_id=invoice_id,
    )


def forget_chase(conn: Conn, invoice_id: str, *, user_id: str) -> None:
    """Take back a counted reminder that never went out."""
    one(
        conn,
        """
        update invoice set chase_count = greatest(chase_count - 1, 0), updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": invoice_id, "user_id": user_id},
        what="invoice", row_id=invoice_id,
    )


def get(conn: Conn, invoice_id: str, *, user_id: str) -> dict | None:
    return conn.execute(
        "select * from invoice where id = %s and user_id = %s", [invoice_id, user_id]
    ).fetchone()


def newest_first(conn: Conn, *, user_id: str) -> list[dict]:
    return conn.execute(
        "select * from invoice where user_id = %s order by created_at desc, id", [user_id]
    ).fetchall()
