"""Conversations and the messages in them."""

from ..db import Conn
from . import one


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
