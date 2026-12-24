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

    There is one task per (kind, subject) in a workspace. The key is unique
    within the workspace (db/016), so naming another workspace's subject
    makes a task here that finds nothing when it fires, and never touches
    the other workspace's task.
    """
    return one(
        conn,
        """
        insert into task
            (user_id, kind, subject_type, subject_id, due_at, status, payload, idempotency_key)
        values
            (%(user_id)s, %(kind)s, %(subject_type)s, %(subject_id)s, %(due_at)s, 'pending',
             %(payload)s, %(key)s)
        on conflict (user_id, idempotency_key) do update
        set due_at = excluded.due_at, status = 'pending', payload = excluded.payload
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


def waiting(conn: Conn, *, user_id: str, kind: str, subject_id: str) -> dict | None:
    """The check-in still to happen: not yet due, or handed to a job."""
    return conn.execute(
        """
        select * from task
        where user_id = %s and kind = %s and subject_id = %s and status in ('pending', 'running')
        """,
        [user_id, kind, subject_id],
    ).fetchone()


def restore(
    conn: Conn, *, user_id: str, kind: str, subject_id: str, due_at: str, fire_again: bool
) -> None:
    """Undo a cancel. One re-armed since for another date is left as it is.
    `fire_again` moves it a millisecond, so that a job queued for the old date
    finds it has moved and it is handed to a new one."""
    conn.execute(
        """
        update task
        set status = 'pending',
            due_at = due_at + case when %(again)s then interval '1 millisecond' else interval '0' end
        where user_id = %(user_id)s and kind = %(kind)s and subject_id = %(subject_id)s
          and due_at = %(due_at)s::timestamptz
          and (status in ('cancelled', 'done') or (%(again)s and status = 'running'))
        """,
        {
            "user_id": user_id, "kind": kind, "subject_id": subject_id,
            "due_at": due_at, "again": fire_again,
        },
    )


def get(conn: Conn, task_id: str, *, user_id: str) -> dict | None:
    return conn.execute(
        "select * from task where id = %s and user_id = %s", [task_id, user_id]
    ).fetchone()


def firing(conn: Conn, task_id: str, *, user_id: str, due_at: str) -> dict | None:
    """The task, if it is still waiting on the firing a job was queued for:
    handed to a job (`running`) and still due when it was. None once it was
    re-armed, cancelled or finished, which makes running a job again safe."""
    return conn.execute(
        """
        select * from task
        where id = %s and user_id = %s and status = 'running' and due_at = %s::timestamptz
        """,
        [task_id, user_id, due_at],
    ).fetchone()


def defer(conn: Conn, task_id: str, *, user_id: str, due_at: str, until: datetime) -> None:
    """Put off the firing that was due at `due_at`, unless it was cancelled or
    moved meanwhile."""
    conn.execute(
        """
        update task set status = 'pending', due_at = %s
        where id = %s and user_id = %s and status = 'running' and due_at = %s::timestamptz
        """,
        [until, task_id, user_id, due_at],
    )


def finish_unless_rearmed(conn: Conn, task_id: str, *, user_id: str, due_at: str) -> None:
    """Mark done, unless something moved the due date while the task ran."""
    conn.execute(
        "update task set status = 'done' where id = %s and user_id = %s and due_at = %s",
        [task_id, user_id, due_at],
    )


def upcoming(conn: Conn, *, user_id: str, limit: int) -> list[dict]:
    return conn.execute(
        """
        select id, kind, subject_type, due_at, payload from task
        where user_id = %s and status = 'pending' order by due_at, id limit %s
        """,
        [user_id, limit],
    ).fetchall()
