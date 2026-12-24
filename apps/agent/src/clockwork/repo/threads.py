"""Conversations and the messages in them."""

from datetime import datetime

from ..context import note_email
from ..db import Conn
from . import one, page
from .today import UNREAD


def create(
    conn: Conn,
    *,
    user_id: str,
    channel: str,
    contact_name: str | None = None,
    contact_email: str | None = None,
) -> str:
    row = conn.execute(
        """
        insert into thread (user_id, channel, contact_name, contact_email)
        values (%s, %s, %s, %s) returning id
        """,
        [user_id, channel, contact_name, contact_email],
    ).fetchone()
    assert row is not None
    return row["id"]


def add_message(conn: Conn, thread_id: str, *, user_id: str, direction: str, body: str) -> dict:
    """Append a message and bump the thread. One statement, so the message
    can only be written if the thread is in this workspace."""
    return one(
        conn,
        """
        with owned as (
            update thread set last_message_at = now()
            where id = %(id)s and user_id = %(user_id)s returning id, user_id
        )
        insert into message (thread_id, user_id, direction, body)
        select id, user_id, %(direction)s::text, %(body)s::text from owned
        returning *
        """,
        {"id": thread_id, "user_id": user_id, "direction": direction, "body": body},
        what="thread", row_id=thread_id,
    )


def set_contact_email(conn: Conn, thread_id: str, *, user_id: str, email: str | None) -> dict:
    return one(
        conn,
        """
        update thread set contact_email = %(email)s
        where id = %(id)s and user_id = %(user_id)s returning *
        """,
        {"id": thread_id, "user_id": user_id, "email": email},
        what="thread", row_id=thread_id,
    )


def lock(conn: Conn, thread_id: str, *, user_id: str) -> None:
    """Hold the conversation until the transaction ends."""
    one(
        conn,
        "select id from thread where id = %(id)s and user_id = %(user_id)s for no key update",
        {"id": thread_id, "user_id": user_id},
        what="thread", row_id=thread_id,
    )


def find_message(
    conn: Conn, thread_id: str, *, user_id: str, direction: str, body: str
) -> dict | None:
    return conn.execute(
        """
        select * from message
        where thread_id = %s and user_id = %s and direction = %s and body = %s limit 1
        """,
        [thread_id, user_id, direction, body],
    ).fetchone()


def written_since(conn: Conn, thread_id: str, *, user_id: str, read: list[str]) -> bool:
    """Whether the client has said something that is not among these messages."""
    return conn.execute(
        """
        select 1 from message
        where thread_id = %s and user_id = %s and direction = 'inbound'
          and id <> all(%s::uuid[]) limit 1
        """,
        [thread_id, user_id, read],
    ).fetchone() is not None


def remove_message(conn: Conn, message_id: str, *, user_id: str) -> None:
    """Take back a message that was recorded but never went out."""
    conn.execute("delete from message where id = %s and user_id = %s", [message_id, user_id])


def get(conn: Conn, thread_id: str, *, user_id: str) -> dict | None:
    return conn.execute(
        "select * from thread where id = %s and user_id = %s", [thread_id, user_id]
    ).fetchone()


def add_received(
    conn: Conn,
    thread_id: str,
    *,
    user_id: str,
    body: str,
    gmail_message_id: str,
    sender: str | None,
    sent_at: datetime,
) -> dict | None:
    """A client's email, once: None if this Gmail message is already here."""
    row = conn.execute(
        """
        insert into message (thread_id, user_id, direction, body, gmail_message_id, sender, sent_at)
        select id, user_id, 'inbound', %(body)s::text, %(gmail)s::text, %(sender)s::text,
               least(%(sent_at)s::timestamptz, now())
        from thread where id = %(id)s and user_id = %(user_id)s
        on conflict (user_id, gmail_message_id) where gmail_message_id is not null do nothing
        returning *
        """,
        {
            "id": thread_id, "user_id": user_id, "body": body, "gmail": gmail_message_id,
            "sender": sender, "sent_at": sent_at,
        },
    ).fetchone()
    if row:
        conn.execute(
            "update thread set last_message_at = greatest(last_message_at, %s) where id = %s and user_id = %s",
            [row["sent_at"], thread_id, user_id],
        )
    return row


def has_received(conn: Conn, gmail_message_id: str, *, user_id: str) -> bool:
    return conn.execute(
        "select 1 from message where user_id = %s and gmail_message_id = %s",
        [user_id, gmail_message_id],
    ).fetchone() is not None


#: A stranger's own words, however they came: by email, from the intake form or
#: pasted in. Which models may read them is limited (context.note_email).
_THEIRS = "(m.gmail_message_id is not null or m.direction = 'inbound')"


def holds_email(conn: Conn, thread_id: str, *, user_id: str) -> bool:
    """Whether the conversation holds anything a client wrote."""
    return conn.execute(
        f"""
        select 1 from message m
        where m.thread_id = %s and m.user_id = %s and {_THEIRS} limit 1
        """,
        [thread_id, user_id],
    ).fetchone() is not None


def sent_before(conn: Conn, thread_id: str, *, user_id: str, body: str) -> bool:
    """Whether the intake form got these words already, in the day before it
    opened this conversation."""
    return conn.execute(
        """
        select 1 from thread this
        join thread t on t.user_id = this.user_id and t.channel = 'intake_form'
            and t.id <> this.id and t.created_at < this.created_at
            and t.created_at > this.created_at - interval '1 day'
        join message m on m.thread_id = t.id and m.user_id = t.user_id
            and m.direction = 'inbound' and m.body = %s
        where this.id = %s and this.user_id = %s limit 1
        """,
        [body, thread_id, user_id],
    ).fetchone() is not None


def set_spam(conn: Conn, thread_id: str, *, user_id: str, reason: str | None) -> dict:
    """Why the conversation is held as spam, or None for not."""
    return one(
        conn,
        """
        update thread set spam_reason = %(reason)s
        where id = %(id)s and user_id = %(user_id)s returning *
        """,
        {"id": thread_id, "user_id": user_id, "reason": reason},
        what="thread", row_id=thread_id,
    )


def closed_deals_hold_email(conn: Conn, *, user_id: str) -> bool:
    """Whether what is known about won and lost work was learnt from a
    client's own words."""
    return conn.execute(
        f"""
        select 1 from deal d
        join message m on m.thread_id = d.thread_id and m.user_id = d.user_id
        where d.user_id = %s and d.stage in ('won', 'lost') and {_THEIRS}
        limit 1
        """,
        [user_id],
    ).fetchone() is not None


def messages(conn: Conn, thread_id: str, *, user_id: str) -> list[dict]:
    """Oldest first. Reading a client's own words this way is noted, which
    decides which models may be asked from then on (context.note_email)."""
    rows = conn.execute(
        "select * from message where thread_id = %s and user_id = %s order by sent_at, id",
        [thread_id, user_id],
    ).fetchall()
    if rows and holds_email(conn, thread_id, user_id=user_id):
        note_email()
    return rows


def latest_first(conn: Conn, *, user_id: str, limit: int, offset: int) -> tuple[list[dict], int]:
    return page(
        conn,
        table="thread",
        where="user_id = %(user_id)s",
        order_by="last_message_at desc nulls last, id",
        params={"user_id": user_id},
        limit=limit,
        offset=offset,
        columns=f"*, {UNREAD.format(t='thread')} as unread",
    )


def mark_read(conn: Conn, thread_id: str, *, user_id: str, message_id: str) -> None:
    """Everything up to this message has been shown. Never moves back, so two
    tabs cannot make a read conversation unread."""
    conn.execute(
        """
        update thread t set read_at = greatest(t.read_at, m.created_at)
        from message m
        where t.id = %(id)s and t.user_id = %(user_id)s and m.id = %(message_id)s
          and m.thread_id = t.id and m.user_id = t.user_id
        """,
        {"id": thread_id, "user_id": user_id, "message_id": message_id},
    )
