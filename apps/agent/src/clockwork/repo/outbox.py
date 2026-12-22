"""Letters on their way out (db/018_outbox_and_idempotency.sql).

Only the executor adds one, in the transaction that carries out an approval;
only the delivery job closes one (delivery.py).
"""

from ..db import Conn
from . import one


def add(conn: Conn, *, user_id: str, approval_id: str, message_id: str) -> str:
    row = conn.execute(
        "insert into outbox (user_id, approval_id, message_id) values (%s, %s, %s) returning id",
        [user_id, approval_id, message_id],
    ).fetchone()
    assert row is not None
    return row["id"]


def to_deliver(conn: Conn, letter_id: str, *, user_id: str) -> dict:
    """The letter, what it says, who to, and the approval behind it."""
    return one(
        conn,
        """
        select o.id, o.status, o.approval_id, o.message_id, a.action_type,
               a.payload->>'invoice_id' as invoice_id, m.thread_id, m.body, t.contact_email
        from outbox o
        join approval a on a.id = o.approval_id and a.user_id = o.user_id
        left join message m on m.id = o.message_id and m.user_id = o.user_id
        left join thread t on t.id = m.thread_id and t.user_id = o.user_id
        where o.id = %(id)s and o.user_id = %(user_id)s
        """,
        {"id": letter_id, "user_id": user_id},
        what="letter", row_id=letter_id,
    )


def mark_sent(conn: Conn, letter_id: str, *, user_id: str, via: str) -> None:
    one(
        conn,
        """
        update outbox set status = 'sent', sent_at = now(), delivered_via = %(via)s, last_error = null
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": letter_id, "user_id": user_id, "via": via},
        what="letter", row_id=letter_id,
    )


def mark_withdrawn(conn: Conn, letter_id: str, *, user_id: str) -> None:
    one(
        conn,
        """
        update outbox set status = 'withdrawn', last_error = null
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": letter_id, "user_id": user_id},
        what="letter", row_id=letter_id,
    )


def mark_failed(conn: Conn, letter_id: str, *, user_id: str, error: str) -> str | None:
    """Delivery gave up. Returns the approval behind the letter, or None if
    the letter was already sent or withdrawn."""
    row = conn.execute(
        """
        update outbox set status = 'failed', last_error = %s
        where id = %s and user_id = %s and status in ('pending', 'failed')
        returning approval_id
        """,
        [error, letter_id, user_id],
    ).fetchone()
    return row["approval_id"] if row else None
