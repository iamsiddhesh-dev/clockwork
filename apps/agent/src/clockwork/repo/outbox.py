"""Letters on their way out (db/018_outbox_and_idempotency.sql).

Only the executor adds one, in the transaction that carries out an approval;
only the delivery job closes one (delivery.py).
"""

from ..db import Conn
from . import one


def add(
    conn: Conn,
    *,
    user_id: str,
    approval_id: str,
    message_id: str,
    transport: str = "stub",
    to_email: str | None = None,
    subject: str | None = None,
) -> str:
    row = conn.execute(
        """
        insert into outbox (user_id, approval_id, message_id, transport, to_email, subject)
        values (%s, %s, %s, %s, %s, %s) returning id
        """,
        [user_id, approval_id, message_id, transport, to_email, subject],
    ).fetchone()
    assert row is not None
    return row["id"]


def to_deliver(conn: Conn, letter_id: str, *, user_id: str) -> dict:
    """The letter, what it says, who from, and the approval behind it."""
    return one(
        conn,
        """
        select o.*, a.action_type, a.payload->>'invoice_id' as invoice_id, m.thread_id, m.body,
               (select name from profile p where p.user_id = o.user_id limit 1) as sender_name
        from outbox o
        join approval a on a.id = o.approval_id and a.user_id = o.user_id
        left join message m on m.id = o.message_id and m.user_id = o.user_id
        where o.id = %(id)s and o.user_id = %(user_id)s
        """,
        {"id": letter_id, "user_id": user_id},
        what="letter", row_id=letter_id,
    )


def recipient(conn: Conn, letter_id: str, *, user_id: str) -> str | None:
    """Who a letter was sent to by email, for the opt-out link in it."""
    row = conn.execute(
        "select to_email from outbox where id::text = %s and user_id = %s and transport = 'gmail'",
        [letter_id, user_id],
    ).fetchone()
    return row["to_email"] if row else None


def begin_sending(conn: Conn, letter_id: str, *, user_id: str, sent_from: str) -> None:
    """Counts towards the mailbox's day from here, before anything is sent. One
    that had failed is on its way again, and a failed one does not count."""
    one(
        conn,
        """
        update outbox set status = 'pending', sending_at = now(), sent_from = %(sent_from)s
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": letter_id, "user_id": user_id, "sent_from": sent_from},
        what="letter", row_id=letter_id,
    )


def set_draft(conn: Conn, letter_id: str, *, user_id: str, draft_id: str | None) -> None:
    one(
        conn,
        "update outbox set draft_id = %(draft)s where id = %(id)s and user_id = %(user_id)s returning id",
        {"id": letter_id, "user_id": user_id, "draft": draft_id},
        what="letter", row_id=letter_id,
    )


def gmail_thread(
    conn: Conn, thread_id: str, *, user_id: str, sent_from: str, subject: str
) -> str | None:
    """The Gmail thread the last letter under this subject started or joined,
    in this conversation and this mailbox. Another mailbox has other ids."""
    row = conn.execute(
        """
        select o.gmail_thread_id from outbox o join message m on m.id = o.message_id
        where o.user_id = %s and m.thread_id = %s and o.status = 'sent' and o.sent_from = %s
          and o.subject in (%s, 'Re: ' || %s) and o.gmail_thread_id is not null
        order by o.sent_at desc limit 1
        """,
        [user_id, thread_id, sent_from, subject, subject],
    ).fetchone()
    return row["gmail_thread_id"] if row else None


def gmail_threads(conn: Conn, *, user_id: str, sent_from: str) -> dict[str, str]:
    """Which conversation each Gmail thread a letter went out on belongs to,
    in this mailbox. Another mailbox has other ids. Latest letter first."""
    rows = conn.execute(
        """
        select o.gmail_thread_id, m.thread_id from outbox o
        join message m on m.id = o.message_id and m.user_id = o.user_id
        where o.user_id = %s and o.sent_from = %s and o.status = 'sent'
          and o.gmail_thread_id is not null
        order by o.sent_at desc
        """,
        [user_id, sent_from],
    ).fetchall()
    found: dict[str, str] = {}
    for row in rows:
        found.setdefault(row["gmail_thread_id"], str(row["thread_id"]))
    return found


def mark_sent(
    conn: Conn,
    letter_id: str,
    *,
    user_id: str,
    via: str,
    gmail_message_id: str | None = None,
    gmail_thread_id: str | None = None,
) -> None:
    one(
        conn,
        """
        update outbox set status = 'sent', sent_at = now(), delivered_via = %(via)s, last_error = null,
                          gmail_message_id = %(message)s, gmail_thread_id = %(thread)s
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {
            "id": letter_id, "user_id": user_id, "via": via,
            "message": gmail_message_id, "thread": gmail_thread_id,
        },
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
