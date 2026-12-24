"""Approvals: the queue between a draft and its side effect."""

from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from ..db import Conn
from . import one

#: What a letter is about, on any list of them: who it is to, how much, and
#: which quote, invoice or posting.
_ABOUT = """
    coalesce(t.contact_name, op.author, op.title) as contact_name,
    coalesce(q.total, i.amount) as amount, coalesce(q.currency, i.currency) as currency,
    i.number as invoice_number, i.status as invoice_status, i.due_at, i.chase_count,
    op.fit_score, op.title as opportunity_title, work.intent as work,
    greatest(0, extract(epoch from a.held_until - now()))::float as held_for
"""
_ABOUT_FROM = """
    left join thread t on t.user_id = a.user_id and t.id::text = a.payload->>'thread_id'
    left join quote q on q.user_id = a.user_id and q.id::text = a.payload->>'quote_id'
    left join invoice i on i.user_id = a.user_id and i.id::text = a.payload->>'invoice_id'
    left join opportunity op on op.user_id = a.user_id
        and op.id::text = a.payload->>'opportunity_id'
    left join lateral (
        select intent from deal where deal.user_id = a.user_id and deal.thread_id = t.id
        order by created_at desc limit 1
    ) work on true
"""

#: An approval with what decides how it would go out (letters.py): who the
#: conversation is with, the workspace's mailbox, whether that person opted
#: out, and the subjects already used with them from this mailbox.
_CARD = f"""
    select a.*, {_ABOUT}, t.contact_email, p.name as sender_name,
           (select m.thread_id::text from outbox o join message m on m.id = o.message_id
            where o.approval_id = a.id and o.user_id = a.user_id) as opened_thread,
           (select o.delivered_via from outbox o
            where o.approval_id = a.id and o.user_id = a.user_id) as delivered_via,
           (select o.last_error from outbox o
            where o.approval_id = a.id and o.user_id = a.user_id) as delivery_error,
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
    {_ABOUT_FROM}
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
        set status = 'executed', decided_at = coalesce(decided_at, now()), executed_at = now(),
            held_until = null, held_job = null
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
        update approval
        set status = 'approved', decided_at = coalesce(decided_at, now()),
            held_until = null, held_job = null
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": approval_id, "user_id": user_id},
        what="approval", row_id=approval_id,
    )


def mark_held(
    conn: Conn, approval_id: str, *, user_id: str, run_id: str, seconds: float
) -> datetime:
    """Decided, and to be carried out by this run's job once `seconds` have
    passed. Returns when that is."""
    return one(
        conn,
        """
        update approval
        set status = 'held', decided_at = now(), last_error = null,
            held_job = (select job_id from agent_run where id = %(run_id)s and user_id = %(user_id)s),
            held_until = now() + make_interval(secs => %(seconds)s)
        where id = %(id)s and user_id = %(user_id)s returning held_until
        """,
        {"id": approval_id, "user_id": user_id, "run_id": run_id, "seconds": seconds},
        what="approval", row_id=approval_id,
    )["held_until"]


def mark_waiting(
    conn: Conn, approval_id: str, *, user_id: str, error: str | None = None
) -> None:
    """Back to waiting for a decision: taken back, or, with an `error`, one
    that could not be carried out."""
    one(
        conn,
        """
        update approval
        set status = 'pending', decided_at = null, held_until = null, held_job = null,
            last_error = %(error)s
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": approval_id, "user_id": user_id, "error": error},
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
    """Turned down, by a person or because there is no longer anything to send.
    No reason is kept: only a card put aside below has one, which is how the
    two are told apart."""
    one(
        conn,
        """
        update approval set status = 'rejected', decided_at = now(), last_error = null
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": approval_id, "user_id": user_id},
        what="approval", row_id=approval_id,
    )


def live_chases(
    conn: Conn, *, user_id: str, invoice_id: str, lock: bool = False
) -> list[dict]:
    """This invoice's reminders nobody has carried out yet, each with the job
    holding it, if one is. With `lock`, their cards are held too."""
    return conn.execute(
        """
        select id, held_job from approval
        where user_id = %s and action_type = 'send_payment_chase'
          and status in ('pending', 'held') and payload->>'invoice_id' = %s
        order by created_at, id
        """ + ("for update" if lock else ""),
        [user_id, invoice_id],
    ).fetchall()


def reject_pending_chases(conn: Conn, *, user_id: str, invoice_id: str) -> list[dict]:
    """Take back every payment reminder nobody has carried out yet. Returns
    each with the job that was holding it, if one was. The caller has locked
    those jobs."""
    return conn.execute(
        """
        with live as (
            select id, held_job from approval
            where user_id = %(user_id)s and action_type = 'send_payment_chase'
              and status in ('pending', 'held') and payload->>'invoice_id' = %(invoice_id)s
            order by created_at, id
            for update
        )
        update approval a
        set status = 'rejected', decided_at = now(), held_until = null, held_job = null,
            last_error = null
        from live where a.id = live.id and a.user_id = %(user_id)s
        returning a.id, a.action_type, live.held_job
        """,
        {"user_id": user_id, "invoice_id": invoice_id},
    ).fetchall()


#: Why a reply was turned down without anyone turning it down.
WRITTEN_SINCE = "The client wrote again after this was drafted, so it was put aside."


def lock_pending_replies(conn: Conn, *, user_id: str, thread_id: str) -> None:
    """Hold the replies waiting on this conversation. Before the conversation
    itself is written to: a card's lock comes first (repo/__init__.py)."""
    conn.execute(
        """
        select 1 from approval
        where user_id = %s and status = 'pending' and action_type = 'send_email'
          and payload->>'thread_id' = %s
        order by created_at, id for update
        """,
        [user_id, thread_id],
    )


def put_aside_replies(conn: Conn, *, user_id: str, thread_id: str) -> None:
    """The client has written, so no reply drafted before answers them. In the
    transaction that saves their message, after `lock_pending_replies`. A card
    put aside can be brought back like any turned down."""
    conn.execute(
        """
        update approval set status = 'rejected', decided_at = now(), last_error = %s
        where user_id = %s and status = 'pending' and action_type = 'send_email'
          and payload->>'thread_id' = %s
        """,
        [WRITTEN_SINCE, user_id, thread_id],
    )


def pending_reply(conn: Conn, *, user_id: str, thread_id: str) -> dict | None:
    """The reply waiting for a decision on this conversation, the newest if
    more than one was brought back."""
    return conn.execute(
        """
        select * from approval
        where user_id = %s and status = 'pending' and action_type = 'send_email'
          and payload->>'thread_id' = %s
        order by created_at desc, id limit 1
        """,
        [user_id, thread_id],
    ).fetchone()


def lock_many(conn: Conn, ids: list[str], *, user_id: str) -> None:
    conn.execute(
        "select 1 from approval where user_id = %s and id = any(%s::uuid[]) order by id for update",
        [user_id, ids],
    )


def waiting(conn: Conn, *, user_id: str, statuses: list[str]) -> list[dict]:
    """Approvals in these states, oldest first: the order to work through them."""
    return conn.execute(
        _CARD + "where a.user_id = %s and a.status = any(%s) order by a.created_at, a.id",
        [user_id, statuses],
    ).fetchall()


def decided(conn: Conn, *, user_id: str, statuses: list[str], limit: int) -> list[dict]:
    return conn.execute(
        f"""
        select a.*, {_ABOUT}, o.delivered_via, o.last_error as delivery_error from approval a
        {_ABOUT_FROM}
        left join outbox o on o.approval_id = a.id and o.user_id = a.user_id
        where a.user_id = %s and a.status = any(%s)
        order by a.decided_at desc nulls last, a.id limit %s
        """,
        [user_id, statuses, limit],
    ).fetchall()


def has_live_reminder(conn: Conn, *, user_id: str, invoice_id: str) -> bool:
    """Whether a payment reminder for this invoice is waiting for a human
    decision, or decided and on its way out."""
    row = conn.execute(
        """
        select 1 as found from approval
        where user_id = %s and status in ('pending', 'held', 'approved')
          and action_type = 'send_payment_chase'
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
    human decision, or for the end of its hold."""
    row = conn.execute(
        """
        select 1 as found from approval
        where user_id = %s and status in ('pending', 'held') and action_type = 'send_email'
          and payload->>'thread_id' = %s
        limit 1
        """,
        [user_id, thread_id],
    ).fetchone()
    return row is not None
