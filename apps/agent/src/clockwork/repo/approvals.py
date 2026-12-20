"""Approvals: the queue between a draft and its side effect."""

from typing import Any

from psycopg.types.json import Jsonb

from ..db import Conn
from . import one


def create(
    conn: Conn,
    *,
    user_id: str,
    run_id: str | None,
    action_type: str,
    risk: str,
    payload: dict,
    rationale: str,
    citations: list,
    state_diff: dict,
) -> dict:
    row = conn.execute(
        """
        insert into approval
            (user_id, run_id, action_type, risk, payload, rationale, citations, state_diff)
        values (%s, %s, %s, %s, %s, %s, %s, %s)
        returning *
        """,
        [
            user_id, run_id, action_type, risk,
            Jsonb(payload), rationale, Jsonb(citations), Jsonb(state_diff),
        ],
    ).fetchone()
    assert row is not None
    return row


def get(conn: Conn, approval_id: str, *, user_id: str) -> dict:
    return one(
        conn,
        "select * from approval where id = %(id)s and user_id = %(user_id)s",
        {"id": approval_id, "user_id": user_id},
        what="approval", row_id=approval_id,
    )


def lock(conn: Conn, approval_id: str, *, user_id: str) -> dict:
    """Read it and hold it until the transaction ends. A second decision on
    the same approval waits here, then sees what the first one did."""
    return one(
        conn,
        "select * from approval where id = %(id)s and user_id = %(user_id)s for update",
        {"id": approval_id, "user_id": user_id},
        what="approval", row_id=approval_id,
    )


def merge_payload(conn: Conn, approval_id: str, *, user_id: str, changes: dict[str, Any]) -> dict:
    return one(
        conn,
        """
        update approval set payload = payload || %(changes)s
        where id = %(id)s and user_id = %(user_id)s returning *
        """,
        {"id": approval_id, "user_id": user_id, "changes": Jsonb(changes)},
        what="approval", row_id=approval_id,
    )


def mark_executed(conn: Conn, approval_id: str, *, user_id: str) -> None:
    one(
        conn,
        """
        update approval set status = 'executed', decided_at = now(), executed_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": approval_id, "user_id": user_id},
        what="approval", row_id=approval_id,
    )


def mark_rejected(conn: Conn, approval_id: str, *, user_id: str) -> None:
    one(
        conn,
        """
        update approval set status = 'rejected', decided_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": approval_id, "user_id": user_id},
        what="approval", row_id=approval_id,
    )


def reject_pending_chases(conn: Conn, *, user_id: str, invoice_id: str) -> None:
    """Take back every payment reminder still waiting for a decision."""
    conn.execute(
        """
        update approval set status = 'rejected', decided_at = now()
        where user_id = %s and action_type = 'send_payment_chase' and status = 'pending'
          and payload->>'invoice_id' = %s
        """,
        [user_id, invoice_id],
    )
