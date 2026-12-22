"""Approvals: the queue between a draft and its side effect."""

from typing import Any

from psycopg.types.json import Jsonb

from ..db import Conn
from . import one

#: An approval with what decides how it would go out (letters.py): who the
#: conversation is with, the workspace's mailbox, whether that person opted
#: out, and the subjects already used with them from this mailbox.
_CARD = """
    select a.*, t.contact_email, p.name as sender_name,
           m.email as mailbox_email, m.status as mailbox_status,
           exists (
               select 1 from suppression s
               where s.user_id = a.user_id and s.email = lower(trim(t.contact_email))
           ) as opted_out,
           (
               select array_agg(o.subject order by o.sent_at desc)
               from outbox o join message sent on sent.id = o.message_id
               where o.user_id = a.user_id and sent.thread_id = t.id and o.status = 'sent'
                 and o.transport = 'gmail' and o.sent_from = m.email
           ) as sent_subjects
    from approval a
    left join thread t on t.user_id = a.user_id and t.id::text = a.payload->>'thread_id'
    left join mailbox m on m.user_id = a.user_id
    left join lateral (
        select name from profile where profile.user_id = a.user_id limit 1
    ) p on true
"""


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


def card(conn: Conn, approval_id: str, *, user_id: str) -> dict:
    return one(
        conn,
        _CARD + "where a.id = %(id)s and a.user_id = %(user_id)s",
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
        update approval
        set status = 'executed', decided_at = coalesce(decided_at, now()), executed_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": approval_id, "user_id": user_id},
        what="approval", row_id=approval_id,
    )


def mark_approved(conn: Conn, approval_id: str, *, user_id: str) -> None:
    """Decided and carried out, with its letter still to be delivered."""
    one(
        conn,
        """
        update approval set status = 'approved', decided_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": approval_id, "user_id": user_id},
        what="approval", row_id=approval_id,
    )


def mark_failed(conn: Conn, approval_id: str, *, user_id: str) -> None:
    """Its letter could not be delivered."""
    one(
        conn,
        """
        update approval set status = 'failed'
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


def waiting(conn: Conn, *, user_id: str, status: str) -> list[dict]:
    """Approvals in one status, oldest first: the order to work through them."""
    return conn.execute(
        _CARD + "where a.user_id = %s and a.status = %s order by a.created_at, a.id",
        [user_id, status],
    ).fetchall()


def decided(conn: Conn, *, user_id: str, statuses: list[str], limit: int) -> list[dict]:
    return conn.execute(
        """
        select a.*, o.delivered_via from approval a
        left join outbox o on o.approval_id = a.id and o.user_id = a.user_id
        where a.user_id = %s and a.status = any(%s)
        order by a.decided_at desc nulls last, a.id limit %s
        """,
        [user_id, statuses, limit],
    ).fetchall()


def has_live_reminder(conn: Conn, *, user_id: str, invoice_id: str) -> bool:
    """Whether a payment reminder for this invoice is waiting for a human
    decision, or approved and on its way out."""
    row = conn.execute(
        """
        select 1 as found from approval
        where user_id = %s and status in ('pending', 'approved') and action_type = 'send_payment_chase'
          and payload->>'invoice_id' = %s
        limit 1
        """,
        [user_id, invoice_id],
    ).fetchone()
    return row is not None


def made_by_run(
    conn: Conn, *, user_id: str, run_id: str, action_type: str, thread_id: str | None = None
) -> dict | None:
    """The card of this kind that a run has already queued, so a job that is
    run again does not queue a second."""
    return conn.execute(
        """
        select * from approval
        where user_id = %(user_id)s and run_id = %(run_id)s and action_type = %(action_type)s
          and (%(thread_id)s::text is null or payload->>'thread_id' = %(thread_id)s::text)
        order by created_at desc, id limit 1
        """,
        {"user_id": user_id, "run_id": run_id, "action_type": action_type, "thread_id": thread_id},
    ).fetchone()


def standing_pitch(conn: Conn, *, user_id: str, opportunity_id: str) -> dict | None:
    """A pitch for this posting that was not turned down: waiting, approved or sent."""
    return conn.execute(
        """
        select * from approval
        where user_id = %s and action_type = 'send_pitch' and status <> 'rejected'
          and payload->>'opportunity_id' = %s
        order by created_at desc, id limit 1
        """,
        [user_id, opportunity_id],
    ).fetchone()


def has_pending_reply(conn: Conn, *, user_id: str, thread_id: str) -> bool:
    """Whether a reply drafted on this conversation is still waiting for a
    human decision."""
    row = conn.execute(
        """
        select 1 as found from approval
        where user_id = %s and status = 'pending' and action_type = 'send_email'
          and payload->>'thread_id' = %s
        limit 1
        """,
        [user_id, thread_id],
    ).fetchone()
    return row is not None
