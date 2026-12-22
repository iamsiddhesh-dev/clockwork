"""Remembered answers to writes that carried an Idempotency-Key
(db/018_outbox_and_idempotency.sql). See clockwork/idempotency.py."""

from typing import Any

from psycopg.types.json import Jsonb

from ..db import Conn
from . import one

#: How long a key is remembered.
KEEP_HOURS = 24


def claim(conn: Conn, *, user_id: str, key: str, request: str) -> bool:
    """Take the key for this transaction. False if it already has an answer.

    While another transaction holds the same key uncommitted, this waits for
    it: if that one commits the key is taken, if it rolls back the key is
    free and this one gets it. A key past its time is taken over.
    """
    row = conn.execute(
        """
        insert into idempotency_key as k (user_id, key, request) values (%s, %s, %s)
        on conflict (user_id, key) do update
            set request = excluded.request, status_code = null, response = null, created_at = now()
            where k.created_at < now() - make_interval(hours => %s)
        returning key
        """,
        [user_id, key, request, KEEP_HOURS],
    ).fetchone()
    return row is not None


def answer(conn: Conn, *, user_id: str, key: str) -> dict:
    """What the write that took this key was asked, and answered."""
    return one(
        conn,
        """
        select request, status_code, response from idempotency_key
        where user_id = %(user_id)s and key = %(id)s
        """,
        {"user_id": user_id, "id": key},
        what="idempotency key", row_id=key,
    )


def save(conn: Conn, *, user_id: str, key: str, status_code: int, response: Any) -> None:
    conn.execute(
        """
        update idempotency_key set status_code = %s, response = %s
        where user_id = %s and key = %s
        """,
        [status_code, Jsonb(response), user_id, key],
    )


def forget_expired(conn: Conn, *, batch: int = 500) -> int:
    """Delete up to `batch` keys past their time, in every workspace the
    caller can see."""
    return conn.execute(
        """
        delete from idempotency_key where (user_id, key) in (
            select user_id, key from idempotency_key
            where created_at < now() - make_interval(hours => %s) limit %s
        )
        """,
        [KEEP_HOURS, batch],
    ).rowcount
