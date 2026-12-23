"""What is waiting for the freelancer, what is happening, and what is next.

Read only, and each a single statement: Today asks for all of it on every
visit, and the app's frame for the counts on every page.
"""

from datetime import datetime

from ..db import Conn

#: Unread: a client's message arrived after the last one they were shown.
UNREAD = """
    exists (select 1 from message u where u.thread_id = {t}.id and u.user_id = {t}.user_id
            and u.direction = 'inbound' and u.created_at > coalesce({t}.read_at, '-infinity'))
"""

#: Every open thing that will not move until the freelancer does something. A
#: letter on its way, or an agent at work, takes the conversation off the list.
_NEEDS = f"""
    with latest as (
        select distinct on (m.thread_id) m.thread_id, m.direction, m.sent_at, m.created_at
        from message m where m.user_id = %(user_id)s
        order by m.thread_id, m.sent_at desc, m.created_at desc
    ), card as (
        select a.*, coalesce(a.payload->>'thread_id', '') as about from approval a
        where a.user_id = %(user_id)s and a.status in ('pending', 'held', 'approved', 'failed')
    ), owed as (
        select i.id, i.number, i.amount, i.currency, i.due_at, d.thread_id, d.intent
        from invoice i join deal d on d.id = i.deal_id and d.user_id = i.user_id
        where i.user_id = %(user_id)s and i.status = 'sent' and i.due_at < %(now)s
    )
    -- a letter to approve, or one that could not be delivered
    select case c.status when 'pending' then 'letter' else 'undelivered' end as kind,
           c.id::text as id, t.id::text as thread_id,
           coalesce(t.contact_name, op.author, op.title) as name, c.action_type,
           coalesce(d.intent, op.title) as about, coalesce(q.total, i.amount) as amount,
           coalesce(q.currency, i.currency) as currency, op.fit_score, i.chase_count as count,
           -- a client's unanswered question has waited longer than the draft has
           case when c.action_type = 'send_email' and l.direction = 'inbound'
                then least(l.sent_at, c.created_at) else c.created_at end as since
    from card c
    left join thread t on t.user_id = c.user_id and t.id::text = c.about
    left join latest l on l.thread_id = t.id
    left join lateral (
        select intent from deal where deal.thread_id = t.id and deal.user_id = c.user_id
        order by created_at desc limit 1
    ) d on true
    left join quote q on q.user_id = c.user_id and q.id::text = c.payload->>'quote_id'
    left join invoice i on i.user_id = c.user_id and i.id::text = c.payload->>'invoice_id'
    left join opportunity op on op.user_id = c.user_id
        and op.id::text = c.payload->>'opportunity_id'
    where c.status in ('pending', 'failed')

    union all
    -- a client who wrote last and has had no answer
    select case when t.spam_reason is null then 'answer' else 'spam' end,
           t.id::text, t.id::text, t.contact_name, null, d.intent,
           d.estimated_value, d.currency, null, null, l.sent_at
    from thread t join latest l on l.thread_id = t.id and l.direction = 'inbound'
    left join lateral (
        select intent, estimated_value, stage, null::text as currency from deal
        where deal.thread_id = t.id and deal.user_id = t.user_id
        order by created_at desc limit 1
    ) d on true
    where t.user_id = %(user_id)s and coalesce(d.stage, '') not in ('won', 'lost')
      and not exists (select 1 from card c where c.about = t.id::text)
      and not exists (select 1 from agent_run r where r.user_id = t.user_id
                      and r.status = 'running' and r.limited_to_thread = t.id)
      -- once read, one that was dealt with is done: a draft was turned down,
      -- or the agent read it and found nothing to say
      and ({UNREAD.format(t="t")} or (t.spam_reason is null
           and not exists (select 1 from approval a where a.user_id = t.user_id
                           and a.payload->>'thread_id' = t.id::text and a.created_at > l.created_at)
           and not exists (select 1 from agent_run r where r.user_id = t.user_id
                           and r.status = 'completed' and r.limited_to_thread = t.id
                           and r.completed_at > l.created_at)))

    union all
    -- late, with no reminder drafted and none scheduled
    select 'late', o.id::text, o.thread_id::text, t.contact_name, null, o.number,
           o.amount, o.currency, null, null, o.due_at
    from owed o left join thread t on t.id = o.thread_id and t.user_id = %(user_id)s
    where not exists (select 1 from card c where c.payload->>'invoice_id' = o.id::text)
      and not exists (select 1 from task k where k.user_id = %(user_id)s
                      and k.kind = 'invoice_chase' and k.subject_id = o.id
                      and k.status in ('pending', 'running'))

    union all
    -- a yes from the client that nobody has invoiced
    select 'to_invoice', q.id::text, d.thread_id::text, t.contact_name, null, d.intent,
           q.total, q.currency, null, null, coalesce(q.decided_at, q.updated_at)
    from quote q join deal d on d.id = q.deal_id and d.user_id = q.user_id
    left join thread t on t.id = d.thread_id and t.user_id = d.user_id
    where q.user_id = %(user_id)s and q.status = 'accepted'
      and not exists (select 1 from invoice i where i.quote_id = q.id
                      and i.user_id = q.user_id and i.status <> 'void')

    union all
    select 'mailbox', 'mailbox', null, m.email, null, null, null, null, null, null, m.connected_at
    from mailbox m where m.user_id = %(user_id)s and m.status = 'lapsed'

    union all
    -- a letter's own job is already here, as the letter
    select 'gave_up', 'gave_up', null, null, null, null, null, null, null, count(*), min(j.finished_at)
    from job j where j.user_id = %(user_id)s and j.status = 'dead' and j.kind <> 'deliver_letter'
    having count(*) > 0
"""


def needs(conn: Conn, *, user_id: str, now: datetime, limit: int = 50) -> list[dict]:
    """Whoever has waited longest first. `now` is the workspace's clock."""
    return conn.execute(
        f"select * from ({_NEEDS}) needs order by since nulls last, id limit %(limit)s",
        {"user_id": user_id, "now": now, "limit": limit},
    ).fetchall()


def working(conn: Conn, *, user_id: str) -> list[dict]:
    """Letters on their way out, and what the agent is doing now."""
    return conn.execute(
        """
        select 'sending' as kind, a.id::text as id, a.action_type, a.status,
               coalesce(t.contact_name, op.author, op.title) as name, t.id::text as thread_id,
               null as label, a.decided_at as at
        from approval a
        left join thread t on t.user_id = a.user_id and t.id::text = a.payload->>'thread_id'
        left join opportunity op on op.user_id = a.user_id
            and op.id::text = a.payload->>'opportunity_id'
        where a.user_id = %(user_id)s and a.status in ('held', 'approved')
        union all
        select 'agent', r.id::text, null, r.status,
               coalesce(t.contact_name, op.author, op.title), t.id::text, r.outcome, r.started_at
        from agent_run r
        left join thread t on t.user_id = r.user_id and t.id = r.limited_to_thread
        left join opportunity op on op.user_id = r.user_id and op.id::text = r.trigger_ref
        where r.user_id = %(user_id)s and r.status = 'running'
          and not exists (select 1 from approval a where a.user_id = r.user_id
                          and a.id::text = r.trigger_ref and a.status in ('held', 'approved'))
        order by at desc, id limit 10
        """,
        {"user_id": user_id},
    ).fetchall()


#: What each scheduled check-in is about, by name.
_CHECK_INS = """
    select k.id::text as id, k.kind, k.subject_type, k.due_at,
           coalesce(t.contact_name, op.author, op.title) as name, t.id::text as thread_id,
           coalesce(i.number, d.intent, op.title) as about,
           coalesce(i.amount, q.total) as amount, coalesce(i.currency, q.currency) as currency
    from task k
    left join quote q on k.subject_type = 'quote' and q.id = k.subject_id and q.user_id = k.user_id
    left join invoice i on k.subject_type = 'invoice' and i.id = k.subject_id
        and i.user_id = k.user_id
    left join opportunity op on k.subject_type = 'opportunity' and op.id = k.subject_id
        and op.user_id = k.user_id
    left join deal d on d.user_id = k.user_id and d.id = coalesce(
        q.deal_id, i.deal_id, op.deal_id, case when k.subject_type = 'deal' then k.subject_id end)
    left join thread t on t.user_id = k.user_id and t.id = coalesce(
        d.thread_id, case when k.subject_type = 'thread' then k.subject_id end)
    where k.user_id = %(user_id)s and k.status = 'pending'
"""


def coming_up(conn: Conn, *, user_id: str, limit: int) -> list[dict]:
    return conn.execute(
        _CHECK_INS + "order by k.due_at, k.id limit %(limit)s",
        {"user_id": user_id, "limit": limit},
    ).fetchall()


def moments(
    conn: Conn, *, user_id: str, now: datetime, since: datetime, until: datetime, limit: int
) -> list[dict]:
    """What the clock across the top marks: what came in and went out since
    `since`, and the check-ins due before `until`. The latest `limit` of each
    kind, so a busy week cannot crowd out the rest. A letter that has not gone
    is marked at `now`, however long it has waited: that is when it is yours."""
    return conn.execute(
        f"""
        select * from (
            select 'received' as kind, null as action, m.id::text as id, m.sent_at as at,
                   t.contact_name as name, t.id::text as thread_id, null as text
            from message m join thread t on t.id = m.thread_id and t.user_id = m.user_id
            where m.user_id = %(user_id)s and m.direction = 'inbound'
              and m.sent_at > %(since)s and t.spam_reason is null
            order by m.sent_at desc limit %(limit)s
        ) received
        union all
        select * from (
            select case a.status when 'executed' then 'sent' when 'pending' then 'letter'
                                 else 'sending' end, a.action_type, a.id::text,
                   case a.status when 'executed' then a.executed_at else %(now)s end as at,
                   coalesce(t.contact_name, op.author, op.title), t.id::text, null
            from approval a
            left join thread t on t.user_id = a.user_id and t.id::text = a.payload->>'thread_id'
            left join opportunity op on op.user_id = a.user_id
                and op.id::text = a.payload->>'opportunity_id'
            where a.user_id = %(user_id)s and a.status in ('executed', 'pending', 'held', 'approved')
              and (a.status <> 'executed' or a.executed_at > %(since)s)
            order by at desc, a.created_at desc limit %(limit)s
        ) letters
        union all
        select * from (
            select 'scored', null, r.id::text, r.completed_at, null, null, r.outcome
            from agent_run r join job j on j.id = r.job_id and j.user_id = r.user_id
            where r.user_id = %(user_id)s and r.status = 'completed'
              and j.kind = 'score_opportunities' and r.completed_at > %(since)s
            order by r.completed_at desc limit %(limit)s
        ) scored
        union all
        select * from (
            select 'next', c.kind, c.id, c.due_at, c.name, c.thread_id, c.about
            from ({_CHECK_INS}) c where c.due_at < %(until)s
            order by c.due_at limit %(limit)s
        ) next
        """,
        {"user_id": user_id, "now": now, "since": since, "until": until, "limit": limit},
    ).fetchall()


def counts(conn: Conn, *, user_id: str, now: datetime) -> dict:
    """The numbers beside the pages' names."""
    row = conn.execute(
        f"""
        select
            (select count(*) from thread t
             where t.user_id = %(user_id)s and {UNREAD.format(t="t")}) as unread,
            (select count(*) from invoice where user_id = %(user_id)s
               and status = 'sent' and due_at < %(now)s) as late,
            (select count(*) from job
             where user_id = %(user_id)s and status = 'dead') as failed
        """,
        {"user_id": user_id, "now": now},
    ).fetchone()
    assert row is not None
    return row


def beginnings(conn: Conn, *, user_id: str) -> dict:
    """For a workspace nobody has written to yet: what there is to start from."""
    row = conn.execute(
        """
        select exists (select 1 from thread where user_id = %(user_id)s)
                or exists (select 1 from approval where user_id = %(user_id)s) as started,
               count(*) as leads,
               count(*) filter (where fit_score >= 60 and status in ('new', 'scored')) as strong
        from opportunity where user_id = %(user_id)s
        """,
        {"user_id": user_id},
    ).fetchone()
    assert row is not None
    return row
