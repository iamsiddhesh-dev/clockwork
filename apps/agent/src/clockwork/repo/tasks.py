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


#: Due by the workspace's own clock: real time plus its demo offset, the same
#: sum clock.now() makes.
_DUE = """
    select t.* from task t
    left join app_setting s on s.user_id = t.user_id
    where t.status = 'pending'
      and t.due_at <= now() + make_interval(secs => coalesce(s.clock_offset_seconds, 0))
"""


def due(conn: Conn, *, user_id: str) -> list[dict]:
    return conn.execute(
        _DUE + " and t.user_id = %s order by t.due_at, t.id", [user_id]
    ).fetchall()


def due_across_workspaces(conn: Conn) -> list[dict]:
    """For the scheduler alone, which serves everyone."""
    return conn.execute(_DUE + " order by t.due_at, t.id").fetchall()


def claim(conn: Conn, task_id: str, *, user_id: str) -> bool:
    """Take a pending task, counting the attempt. False if someone else has
    it: of two overlapping ticks, only one update can match `pending`."""
    row = conn.execute(
        """
        update task set status = 'running', attempts = attempts + 1
        where id = %s and user_id = %s and status = 'pending' returning id
        """,
        [task_id, user_id],
    ).fetchone()
    return row is not None


def set_status(conn: Conn, task_id: str, *, user_id: str, status: str) -> None:
    conn.execute(
        "update task set status = %s where id = %s and user_id = %s", [status, task_id, user_id]
    )


def defer(conn: Conn, task_id: str, *, user_id: str, due_at: datetime) -> None:
    conn.execute(
        "update task set status = 'pending', due_at = %s where id = %s and user_id = %s",
        [due_at, task_id, user_id],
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
