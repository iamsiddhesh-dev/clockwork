"""What the Clients, Money and Activity pages list. Read only, each a single
statement."""

from ..db import Conn
from .today import UNREAD

#: The newest live row of `table` for the conversation `t`.
_ON_THREAD = """
    select x.* from {table} x join deal dd on dd.id = x.deal_id and dd.user_id = x.user_id
    where dd.thread_id = t.id and x.user_id = t.user_id and x.status <> 'void'
    order by x.created_at desc, x.id limit 1
"""


def conversations(conn: Conn, *, user_id: str, limit: int, thread_id: str | None = None) -> list[dict]:
    """Every conversation with what is known about the work, latest first.
    `thread_id` asks for one."""
    return conn.execute(
        f"""
        select t.id::text as id, t.contact_name as name, t.spam_reason,
               coalesce(t.last_message_at, t.created_at) as at,
               {UNREAD.format(t="t")} as unread,
               d.stage, d.intent, d.estimated_value, l.direction as last_direction,
               q.status as quote_status, q.total as quote_total, q.currency as quote_currency,
               i.number as invoice_number, i.status as invoice_status,
               i.amount as invoice_amount, i.currency as invoice_currency, i.due_at, i.paid_at,
               s.status as sending_status, s.action_type as sending_action,
               exists (select 1 from agent_run r where r.user_id = t.user_id
                       and r.status = 'running' and r.limited_to_thread = t.id) as writing
        from thread t
        left join lateral (
            select * from deal where deal.thread_id = t.id and deal.user_id = t.user_id
            order by created_at desc, id limit 1
        ) d on true
        left join lateral (
            select direction from message m where m.thread_id = t.id and m.user_id = t.user_id
            order by m.sent_at desc, m.created_at desc limit 1
        ) l on true
        left join lateral ({_ON_THREAD.format(table="quote")}) q on true
        left join lateral ({_ON_THREAD.format(table="invoice")}) i on true
        left join lateral (
            select status, action_type from approval a
            where a.user_id = t.user_id and a.status in ('held', 'approved')
              and a.payload->>'thread_id' = t.id::text
            order by a.created_at desc limit 1
        ) s on true
        where t.user_id = %(user_id)s
          and (%(thread_id)s::uuid is null or t.id = %(thread_id)s::uuid)
        order by at desc, t.id limit %(limit)s
        """,
        {"user_id": user_id, "limit": limit, "thread_id": thread_id},
    ).fetchall()


def letter_on_thread(conn: Conn, thread_id: str, *, user_id: str) -> str | None:
    """The letter a client's page shows: the newest still to be decided or on
    its way, else one turned down in the last day with nothing said since, so
    that it can still be brought back there."""
    row = conn.execute(
        """
        select a.id from approval a
        left join opportunity op on op.user_id = a.user_id
            and op.id::text = a.payload->>'opportunity_id'
        left join deal opened on opened.id = op.deal_id and opened.user_id = a.user_id
        where a.user_id = %(user_id)s
          and coalesce(a.payload->>'thread_id', opened.thread_id::text) = %(thread_id)s::text
          and (a.status in ('pending', 'held', 'approved', 'failed')
               or (a.status = 'rejected' and a.decided_at > now() - interval '1 day'
                   and not exists (select 1 from message m where m.user_id = a.user_id
                                   and m.thread_id = %(thread_id)s::uuid
                                   and m.created_at > a.decided_at)
                   -- a reminder for a settled invoice cannot come back
                   and not exists (select 1 from invoice i where i.user_id = a.user_id
                                   and i.id::text = a.payload->>'invoice_id'
                                   and a.action_type = 'send_payment_chase'
                                   and i.status <> 'sent')))
        order by (a.status = 'rejected'), a.created_at desc, a.id limit 1
        """,
        {"user_id": user_id, "thread_id": thread_id},
    ).fetchone()
    return str(row["id"]) if row else None


def money(conn: Conn, *, user_id: str, limit: int) -> list[dict]:
    """Invoices, and the quotes nobody has invoiced yet, newest first. A draft
    is listed only while its letter can still go."""
    return conn.execute(
        """
        with card as (
            select a.status, a.action_type,
                   coalesce(a.payload->>'invoice_id', a.payload->>'quote_id') as about
            from approval a
            where a.user_id = %(user_id)s and a.status in ('pending', 'held', 'approved', 'failed')
              and a.action_type in ('send_quote', 'send_invoice', 'send_payment_chase')
        ), owed as (
            select 'invoice' as kind, i.id, i.deal_id, i.number, i.amount, i.currency, i.status,
                   i.due_at, i.paid_at, i.chase_count,
                   coalesce(i.paid_at, i.issued_at, i.created_at) as at
            from invoice i where i.user_id = %(user_id)s and i.status <> 'void'
            union all
            select 'quote', q.id, q.deal_id, null, q.total, q.currency, q.status,
                   null, null, 0, coalesce(q.decided_at, q.sent_at, q.created_at)
            from quote q
            where q.user_id = %(user_id)s and q.status in ('draft', 'sent', 'accepted', 'expired')
              and not exists (select 1 from invoice i where i.quote_id = q.id
                              and i.user_id = q.user_id and i.status <> 'void')
        )
        select o.kind, o.id::text as id, o.number, o.amount, o.currency, o.status, o.due_at,
               o.paid_at, o.chase_count, o.at, d.thread_id::text as thread_id,
               t.contact_name as name, d.intent as about,
               c.status as letter_status, c.action_type as letter_action
        from owed o
        join deal d on d.id = o.deal_id and d.user_id = %(user_id)s
        left join thread t on t.id = d.thread_id and t.user_id = d.user_id
        left join lateral (
            select status, action_type from card where card.about = o.id::text limit 1
        ) c on true
        where o.status <> 'draft' or c.status is not null
        order by o.at desc, o.id limit %(limit)s
        """,
        {"user_id": user_id, "limit": limit},
    ).fetchall()


#: Each run with who it was about. A run names what set it off (`trigger_ref`):
#: a conversation, a letter, a check-in, a quote, an invoice, a deal or a
#: posting. A check-in's is followed on to its subject.
_RUNS = """
    select r.id::text as id, r.status, r.trigger_type, r.started_at, r.outcome, r.error,
           r.total_cost_usd as cost_usd, j.kind as job_kind,
           coalesce(t.contact_name, op.author, op.title) as name,
           t.id::text as thread_id, op.id::text as opportunity_id
    from agent_run r
    left join job j on j.id = r.job_id and j.user_id = r.user_id
    left join approval a on a.user_id = r.user_id and a.id::text = r.trigger_ref
    left join task k on k.user_id = r.user_id and k.id::text = r.trigger_ref
    cross join lateral (select coalesce(k.subject_id::text, r.trigger_ref) as ref) x
    left join quote q on q.user_id = r.user_id
        and q.id::text = coalesce(a.payload->>'quote_id', x.ref)
    left join invoice i on i.user_id = r.user_id
        and i.id::text = coalesce(a.payload->>'invoice_id', x.ref)
    left join opportunity op on op.user_id = r.user_id
        and op.id::text = coalesce(a.payload->>'opportunity_id', x.ref)
    left join deal d on d.user_id = r.user_id
        and d.id::text = coalesce(q.deal_id::text, i.deal_id::text, op.deal_id::text, x.ref)
    left join thread t on t.user_id = r.user_id and t.id::text = coalesce(
        r.limited_to_thread::text, a.payload->>'thread_id', d.thread_id::text, x.ref)
    where r.user_id = %(user_id)s
"""


def activity(conn: Conn, *, user_id: str, limit: int, offset: int) -> list[dict]:
    return conn.execute(
        _RUNS + "order by r.started_at desc, r.id limit %(limit)s offset %(offset)s",
        {"user_id": user_id, "limit": limit, "offset": offset},
    ).fetchall()


def activity_of(conn: Conn, run_id: str, *, user_id: str) -> dict | None:
    return conn.execute(
        _RUNS + "and r.id = %(id)s::uuid", {"user_id": user_id, "id": run_id}
    ).fetchone()


def run_counts(conn: Conn, *, user_id: str) -> dict:
    row = conn.execute(
        """
        select count(*) as total,
               count(*) filter (where started_at > now() - interval '1 day') as recent
        from agent_run where user_id = %s
        """,
        [user_id],
    ).fetchone()
    assert row is not None
    return row
