"""The counts and sums behind the Overview and the app chrome.

Read only. Everything is added up by postgres, so what comes back is a handful
of rows however much history a workspace has.
"""

from datetime import datetime

from ..db import Conn


def status(conn: Conn, *, user_id: str, day_start: datetime) -> dict:
    """What the app chrome polls, in one statement."""
    row = conn.execute(
        """
        select
            (select count(*) from approval
             where user_id = %(user_id)s and status = 'pending') as pending_approvals,
            (select count(*) from approval
             where user_id = %(user_id)s and status in ('held', 'approved')) as sending,
            exists (select 1 from agent_run
                    where user_id = %(user_id)s and status = 'running') as running,
            (select count(*) from task
             where user_id = %(user_id)s and status = 'pending') as pending_tasks,
            (select coalesce(sum(cost_usd), 0) from token_ledger
             where user_id = %(user_id)s and created_at >= %(day_start)s) as spent_today,
            (select daily_spend_cap_usd from app_setting
             where user_id = %(user_id)s) as daily_cap,
            (select name from profile where user_id = %(user_id)s limit 1) as name,
            (select status from mailbox where user_id = %(user_id)s) as mailbox
        """,
        {"user_id": user_id, "day_start": day_start},
    ).fetchone()
    assert row is not None
    return row


def figures(conn: Conn, *, user_id: str, now: datetime) -> dict:
    """Totals over the whole pipeline. `now` is the workspace's clock, which
    decides what is overdue."""
    row = conn.execute(
        """
        select o.*, q.*, i.*,
            (select coalesce(jsonb_object_agg(action_type, n), '{}'::jsonb)
             from (select action_type, count(*) as n from approval
                   where user_id = %(user_id)s and status = 'pending'
                   group by action_type) p) as pending_by_type
        from
            (select count(*) as opportunities,
                    count(fit_score) as scored,
                    count(*) filter (where fit_score >= 60) as strong,
                    count(*) filter (where status in ('pitched', 'converted')) as pitched
             from opportunity where user_id = %(user_id)s) o,
            (select count(*) as quotes,
                    count(*) filter (where status = 'sent') as quotes_sent,
                    count(*) filter (where status = 'accepted') as quotes_accepted
             from quote where user_id = %(user_id)s) q,
            (select coalesce(sum(amount) filter (where status = 'sent'), 0) as outstanding,
                    coalesce(sum(amount) filter (where status = 'paid'), 0) as collected,
                    count(*) filter (where status = 'sent' and due_at < %(now)s) as overdue,
                    -- whole days per invoice, then averaged
                    avg(floor(extract(epoch from paid_at - issued_at) / 86400))
                        as avg_days_to_paid,
                    count(*) filter (where status in ('sent', 'paid')) as invoices_issued,
                    count(*) filter (where chase_count > 0) as invoices_chased,
                    coalesce(sum(chase_count), 0) as reminders
             from invoice where user_id = %(user_id)s) i
        """,
        {"user_id": user_id, "now": now},
    ).fetchone()
    assert row is not None
    return row


def recent_runs(conn: Conn, *, user_id: str, window: int, show: int) -> list[dict]:
    """The newest `show` runs. Each row also carries how many of the newest
    `window` runs there are, finished, and succeeded."""
    return conn.execute(
        """
        with latest as (
            select id, trigger_type, status, started_at, outcome, total_cost_usd
            from agent_run where user_id = %(user_id)s
            order by started_at desc limit %(window)s
        )
        select *,
            count(*) over () as total,
            count(*) filter (where status = 'completed') over () as completed,
            count(*) filter (where status in ('completed', 'failed')) over () as finished
        from latest order by started_at desc limit %(show)s
        """,
        {"user_id": user_id, "window": window, "show": show},
    ).fetchall()


def tool_usage(conn: Conn, *, user_id: str, window: int) -> list[dict]:
    """Calls, cost and last use per tool, over the newest `window` events."""
    return conn.execute(
        """
        select tool_name, count(*) as calls, max(created_at) as last_at,
               coalesce(sum(cost_usd), 0) as cost_usd
        from (select tool_name, cost_usd, created_at from agent_event
              where user_id = %(user_id)s
              order by created_at desc limit %(window)s) latest
        where tool_name is not null
        group by tool_name
        """,
        {"user_id": user_id, "window": window},
    ).fetchall()


def activity(conn: Conn, *, user_id: str, limit: int) -> list[dict]:
    """The latest events, without the agent's own replies: the tool call
    each one asks for is an event too."""
    return conn.execute(
        """
        select id, run_id, kind, tool_name, rationale, cost_usd, created_at
        from agent_event where user_id = %s and not (kind = 'model_call' and payload ? 'step')
        order by created_at desc limit %s
        """,
        [user_id, limit],
    ).fetchall()


def daily_costs(conn: Conn, *, user_id: str, since: datetime) -> dict[str, float]:
    """Model spend per UTC day. Days without any are absent."""
    rows = conn.execute(
        """
        select to_char(created_at at time zone 'utc', 'YYYY-MM-DD') as day,
               sum(cost_usd) as usd
        from token_ledger where user_id = %s and created_at >= %s group by 1
        """,
        [user_id, since],
    ).fetchall()
    return {row["day"]: row["usd"] for row in rows}
