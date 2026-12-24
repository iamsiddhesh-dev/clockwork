"""What the ops page counts, across every workspace, and the counts it keeps.

Everything here spans workspaces, so none of it takes a `user_id`, and every
caller is as the service (db.as_service). Numbers, kinds and job ids come
back: never a message, a name or the text of an error, which may quote one.
"""

from datetime import datetime

from ..db import Conn

#: Counts are kept this long.
KEEP_DAYS = 30


def tally(conn: Conn, *, name: str, label: str) -> None:
    """One more of `name` for `label` this hour."""
    conn.execute(
        """
        insert into ops_tally as t (hour, name, label, n)
        values (date_trunc('hour', now()), %s, %s, 1)
        on conflict (hour, name, label) do update set n = t.n + 1
        """,
        [name, label],
    )


def forget_old(conn: Conn) -> None:
    conn.execute(
        "delete from ops_tally where hour < now() - make_interval(days => %s)", [KEEP_DAYS]
    )


def tallies(conn: Conn, *, hours: int) -> list[dict]:
    """Each name and label's count over this hour and the `hours - 1` before."""
    return conn.execute(
        """
        select name, label, sum(n)::bigint as n from ops_tally
        where hour > date_trunc('hour', now()) - make_interval(hours => %s)
        group by name, label order by name, label
        """,
        [hours],
    ).fetchall()


def queue(conn: Conn) -> list[dict]:
    """Jobs not finished, and dead ones, by kind. `due` may run now; `later`
    waits for its time, such as a retry backing off."""
    return conn.execute(
        """
        select kind,
               count(*) filter (where status = 'queued' and run_after <= now()) as due,
               count(*) filter (where status = 'queued' and run_after > now()) as later,
               count(*) filter (where status = 'leased') as running,
               count(*) filter (where status = 'dead') as dead,
               extract(epoch from now() - min(run_after)
                   filter (where status = 'queued' and run_after <= now()))::float
                   as oldest_seconds
        from job where status in ('queued', 'leased', 'dead')
        group by kind order by kind
        """
    ).fetchall()


def lag(conn: Conn, *, days: int, waiting_priority: int) -> list[dict]:
    """How long jobs waited to be picked up, over the last `days`: the ones
    someone was watching, and the rest.

    First attempts only, and ones not since put back: a retry, or giving up,
    moves `run_after`, and what is left would not be a wait."""
    return conn.execute(
        """
        select priority <= %s as waiting, count(*) as n,
               percentile_cont(0.5) within group (order by seconds) as p50,
               percentile_cont(0.95) within group (order by seconds) as p95
        from (
            select priority, extract(epoch from leased_at - run_after)::float as seconds
            from job
            where attempts = 1 and status in ('succeeded', 'leased')
              and leased_at > now() - make_interval(days => %s)
        ) picked
        group by 1 order by 1 desc
        """,
        [waiting_priority, days],
    ).fetchall()


def dead_jobs(conn: Conn, *, limit: int) -> list[dict]:
    """The latest jobs that gave up: the type of what stopped them, and not the
    rest of the message."""
    return conn.execute(
        """
        select id, kind, attempts, finished_at, split_part(last_error, ':', 1) as error
        from job where status = 'dead'
        order by finished_at desc nulls last, id limit %s
        """,
        [limit],
    ).fetchall()


def allowances(conn: Conn, *, excluding: list[str]) -> list[dict]:
    """Each limit of each model's allowance, as last counted."""
    return conn.execute(
        """
        select b.budget, k.metric, k.capacity, k.remaining, k.refilled_at,
               b.blocked_until, b.open_until
        from llm_budget b join llm_bucket k using (budget)
        where b.budget not like all(%s)
        order by b.budget, k.metric
        """,
        [[prefix + "%" for prefix in excluding]],
    ).fetchall()


def spent_since(conn: Conn, *, since: datetime) -> list[dict]:
    """What every workspace's calls to each model used, from the ledger."""
    return conn.execute(
        """
        select model_id, coalesce(sum(requests), 0)::bigint as requests,
               sum(input_tokens + output_tokens)::bigint as tokens
        from token_ledger where created_at >= %s
        group by model_id order by model_id
        """,
        [since],
    ).fetchall()


def approval_latency(conn: Conn, *, days: int) -> dict:
    """From a draft to a person's decision, and from the decision to the letter
    having gone, over the last `days`. And what is waiting now."""
    row = conn.execute(
        """
        with decided as (
            select extract(epoch from decided_at - created_at)::float as to_decide,
                   extract(epoch from executed_at - decided_at)::float as to_send
            from approval where decided_at > now() - make_interval(days => %s)
              -- put aside by a client's message, not decided by a person
              and not (status = 'rejected' and last_error is not null)
        )
        select count(*) as decided,
               percentile_cont(0.5) within group (order by to_decide) as decide_p50,
               percentile_cont(0.95) within group (order by to_decide) as decide_p95,
               count(to_send) as sent,
               percentile_cont(0.5) within group (order by to_send) as send_p50,
               percentile_cont(0.95) within group (order by to_send) as send_p95,
               (select count(*) from approval where status = 'pending') as pending,
               (select extract(epoch from now() - min(created_at))::float
                from approval where status = 'pending') as oldest_pending_seconds
        from decided
        """,
        [days],
    ).fetchone()
    assert row is not None
    return row
