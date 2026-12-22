"""Conversations and the messages in them."""

from ..db import Conn
from . import one, page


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


def remove_message(conn: Conn, message_id: str, *, user_id: str) -> None:
    """Take back a message that was recorded but never went out."""
    conn.execute("delete from message where id = %s and user_id = %s", [message_id, user_id])


def get(conn: Conn, thread_id: str, *, user_id: str) -> dict | None:
    return conn.execute(
        "select * from thread where id = %s and user_id = %s", [thread_id, user_id]
    ).fetchone()


def messages(conn: Conn, thread_id: str, *, user_id: str) -> list[dict]:
    """Oldest first."""
    return conn.execute(
        "select * from message where thread_id = %s and user_id = %s order by sent_at, id",
        [thread_id, user_id],
    ).fetchall()


def latest_first(conn: Conn, *, user_id: str, limit: int, offset: int) -> tuple[list[dict], int]:
    return page(
        conn,
        table="thread",
        where="user_id = %(user_id)s",
        order_by="last_message_at desc nulls last, id",
        params={"user_id": user_id},
        limit=limit,
        offset=offset,
    )
