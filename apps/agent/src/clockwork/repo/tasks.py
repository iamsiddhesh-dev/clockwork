"""Scheduled check-ins."""

from datetime import datetime

from psycopg.types.json import Jsonb

from ..db import Conn
from . import one


def arm(
    conn: Conn,
    *,
    user_id: str,
    kind: str,
    subject_type: str,
    subject_id: str,
    due_at: datetime,
    reason: str,
) -> str:
    """Schedule a check-in, or move the one that already exists.

    There is one task per (kind, subject). The key is unique across all
    workspaces, so the conflict branch checks the owner: without that,
    naming another workspace's subject would hand its task over.
    """
    return one(
        conn,
        """
        insert into task
            (user_id, kind, subject_type, subject_id, due_at, status, payload, idempotency_key)
        values
            (%(user_id)s, %(kind)s, %(subject_type)s, %(subject_id)s, %(due_at)s, 'pending',
             %(payload)s, %(key)s)
        on conflict (idempotency_key) do update
        set due_at = excluded.due_at, status = 'pending', payload = excluded.payload
        where task.user_id = excluded.user_id
        returning id
        """,
        {
            "user_id": user_id,
            "kind": kind,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "due_at": due_at,
            "payload": Jsonb({"reason": reason}),
            "key": f"{kind}:{subject_type}:{subject_id}",
        },
        what=subject_type, row_id=subject_id,
    )["id"]


def cancel_pending(conn: Conn, *, user_id: str, kind: str, subject_id: str) -> None:
    """Cancelled rather than deleted, so what was scheduled and why survives."""
    conn.execute(
        """
        update task set status = 'cancelled'
        where user_id = %s and kind = %s and subject_id = %s and status = 'pending'
        """,
        [user_id, kind, subject_id],
    )
