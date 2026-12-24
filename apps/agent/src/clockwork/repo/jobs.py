"""The job queue (db/017_jobs.sql).

A job is leased, not claimed: whoever takes one holds it until
`lease_until` and must renew it while it works. Every function that closes
or renews a lease takes the attempt number it was leased with (`fence`) and
does nothing once that is no longer the job's current attempt, so a worker
whose lease ran out cannot touch the job after someone else has taken it.

`lease`, `reap`, `durations` and `forget_finished` span workspaces when
called as the service, which is what the worker does. The rest are a
workspace's own.
"""

from typing import Any

from psycopg.types.json import Jsonb

from ..db import Conn
from . import page

#: Priority of a job someone is watching a screen for. Lower runs first; the
#: default, for work nobody is waiting on, is 100.
SOMEONE_IS_WAITING = 10
#: Priority of work nobody is waiting on.
BACKGROUND = 100

#: The reason a reaped job gives.
LEASE_EXPIRED = "the worker stopped before the job finished (its lease ran out)"


def enqueue(
    conn: Conn,
    *,
    user_id: str,
    kind: str,
    payload: dict[str, Any] | None = None,
    priority: int = 100,
    max_attempts: int = 5,
    idempotency_key: str | None = None,
    run_in_seconds: float = 0,
) -> str | None:
    """Queue a job to run now, or no sooner than `run_in_seconds` from now.
    With a key, a second enqueue of the same key in this workspace queues
    nothing and returns None."""
    row = conn.execute(
        """
        insert into job
            (user_id, kind, payload, priority, max_attempts, idempotency_key, run_after)
        values (%s, %s, %s, %s, %s, %s, now() + make_interval(secs => %s))
        on conflict (user_id, idempotency_key) do nothing
        returning id
        """,
        [
            user_id, kind, Jsonb(payload or {}), priority, max_attempts, idempotency_key,
            run_in_seconds,
        ],
    ).fetchone()
    return row["id"] if row else None


def lease(
    conn: Conn,
    *,
    kinds: list[str],
    worker: str,
    lease_seconds: float,
    limit: int = 1,
    user_id: str | None = None,
    max_priority: int | None = None,
) -> list[dict]:
    """Take up to `limit` runnable jobs of these kinds, most urgent first,
    and with `max_priority` none less urgent than that.

    `skip locked` lets workers that lease at the same moment pass over each
    other's rows instead of queueing on them, so each job goes to exactly
    one of them. Taking a lease counts an attempt, before any work is done:
    a job that kills its worker still runs out of attempts.

    The pick is a `materialized` CTE so that it runs once. Written as a
    subquery in FROM (or `id in (...)`), postgres may run it again for each
    row it joins: the second run skips the row the first one just locked
    and returns the next, and `limit 1` leased two jobs.
    """
    return conn.execute(
        """
        with picked as materialized (
            select id from job
            where status = 'queued' and run_after <= now() and kind = any(%(kinds)s)
              and (%(user_id)s::uuid is null or user_id = %(user_id)s::uuid)
              and (%(max_priority)s::int is null or priority <= %(max_priority)s::int)
            order by priority, run_after, id
            limit %(limit)s
            for update skip locked
        )
        update job j
        set status = 'leased', attempts = j.attempts + 1, leased_by = %(worker)s,
            leased_at = now(), lease_until = now() + make_interval(secs => %(lease)s)
        from picked
        where j.id = picked.id
        returning j.*
        """,
        {
            "worker": worker,
            "lease": lease_seconds,
            "kinds": kinds,
            "limit": limit,
            "user_id": user_id,
            "max_priority": max_priority,
        },
    ).fetchall()


def renew(conn: Conn, job_id: str, *, user_id: str, fence: int, lease_seconds: float) -> bool:
    """Extend a lease still held. False once it is not."""
    row = conn.execute(
        """
        update job set lease_until = now() + make_interval(secs => %s)
        where id = %s and user_id = %s and status = 'leased' and attempts = %s
        returning id
        """,
        [lease_seconds, job_id, user_id, fence],
    ).fetchone()
    return row is not None


def hold(conn: Conn, job_id: str, *, user_id: str, fence: int) -> bool:
    """Whether the lease is still held, and keep it so until the transaction
    ends: freeing or taking the job waits for this lock, so nothing written
    here can land after another worker has started on the same job."""
    row = conn.execute(
        """
        select 1 as held from job
        where id = %s and user_id = %s and status = 'leased' and attempts = %s
        for share
        """,
        [job_id, user_id, fence],
    ).fetchone()
    return row is not None


def lock(conn: Conn, job_id: str, *, user_id: str) -> None:
    """Hold the job, if there still is one, until the transaction ends: no
    worker can lease it, and one that has it cannot get past `hold`."""
    conn.execute(
        "select 1 from job where id = %s and user_id = %s for update", [job_id, user_id]
    )


def call_off(conn: Conn, job_id: str, *, user_id: str) -> None:
    """Forget a job no longer wanted."""
    conn.execute("delete from job where id = %s and user_id = %s", [job_id, user_id])


def call_off_waiting(conn: Conn, *, user_id: str, kind: str) -> None:
    """Forget the jobs of this kind that no run is following and no worker has
    begun, passing over one being leased right now."""
    conn.execute(
        """
        delete from job where id in (
            select id from job
            where user_id = %(user_id)s and kind = %(kind)s and status = 'queued'
              and not payload ? 'run_id'
            for update skip locked
        ) and user_id = %(user_id)s
        """,
        {"user_id": user_id, "kind": kind},
    )


def succeed(conn: Conn, job_id: str, *, user_id: str, fence: int) -> bool:
    """Close a job that did its work. False if the lease had been lost."""
    row = conn.execute(
        """
        update job set status = 'succeeded', lease_until = null, finished_at = now()
        where id = %s and user_id = %s and status = 'leased' and attempts = %s
        returning id
        """,
        [job_id, user_id, fence],
    ).fetchone()
    return row is not None


def fail(
    conn: Conn,
    job_id: str,
    *,
    user_id: str,
    fence: int,
    error: str,
    retry_in_seconds: float | None,
    spends_attempt: bool = True,
) -> str | None:
    """Record a failed attempt: back to the queue after `retry_in_seconds`,
    or dead when that is None or the attempts are used up. Returns the new
    status, or None if the lease had been lost.

    Without `spends_attempt` the job is allowed one attempt more, so a wait
    for something that is nobody's fault costs it none. `attempts` itself
    only goes up: it is the fence."""
    row = conn.execute(
        """
        update job set
            status = case when %(retry)s::float is not null
                               and attempts < max_attempts + %(free)s
                          then 'queued' else 'dead' end,
            max_attempts = max_attempts + %(free)s,
            run_after = now() + make_interval(secs => coalesce(%(retry)s::float, 0)),
            finished_at = case when %(retry)s::float is not null
                                    and attempts < max_attempts + %(free)s
                               then null else now() end,
            lease_until = null, leased_by = null, last_error = %(error)s
        where id = %(id)s and user_id = %(user_id)s and status = 'leased' and attempts = %(fence)s
        returning status
        """,
        {
            "retry": retry_in_seconds, "error": error, "id": job_id, "user_id": user_id,
            "fence": fence, "free": 0 if spends_attempt else 1,
        },
    ).fetchone()
    return row["status"] if row else None


def reap(conn: Conn) -> list[dict]:
    """Free every lease that ran out: back to the queue, or dead if that was
    its last attempt. A run the dead worker had open is closed as failed,
    except one that belongs to the job itself (`payload.run_id`, which the
    next attempt carries on) while the job still has attempts left."""
    return conn.execute(
        """
        with expired as (
            update job set
                status = case when attempts < max_attempts then 'queued' else 'dead' end,
                finished_at = case when attempts < max_attempts then null else now() end,
                run_after = now(), lease_until = null, leased_by = null,
                last_error = %(why)s
            where status = 'leased' and lease_until < now()
            returning id, user_id, kind, payload, status, attempts
        ), closed as (
            update agent_run r
            set status = 'failed', completed_at = now(), error = %(why)s
            from expired where r.job_id = expired.id and r.status = 'running'
              and (expired.status = 'dead'
                   or r.id::text is distinct from expired.payload->>'run_id')
        )
        select * from expired
        """,
        {"why": LEASE_EXPIRED},
    ).fetchall()


def durations(conn: Conn, *, kinds: list[str], last: int = 100) -> dict[str, dict]:
    """p95 seconds over each kind's latest `last` successful attempts, and
    how many there were. Bounded by `last`, not by how many jobs the table
    holds: an index scan per kind."""
    rows = conn.execute(
        """
        select k.kind, count(d.seconds) as n,
               percentile_cont(0.95) within group (order by d.seconds) as p95
        from unnest(%(kinds)s::text[]) as k(kind)
        cross join lateral (
            select extract(epoch from finished_at - leased_at) as seconds
            from job
            where status = 'succeeded' and kind = k.kind
            order by finished_at desc
            limit %(last)s
        ) d
        group by k.kind
        """,
        {"kinds": kinds, "last": last},
    ).fetchall()
    return {r["kind"]: {"n": r["n"], "p95": float(r["p95"])} for r in rows}


def forget_finished(conn: Conn, *, days: int = 14, batch: int = 500) -> int:
    """Delete up to `batch` succeeded jobs older than `days`. Dead ones stay
    until retried. In batches, so a backlog is worked off a drain at a time
    instead of holding up one drain for seconds."""
    return conn.execute(
        """
        delete from job where id in (
            select id from job
            where status = 'succeeded' and finished_at < now() - make_interval(days => %s)
            limit %s
        )
        """,
        [days, batch],
    ).rowcount


def seconds_to_next(
    conn: Conn, *, kinds: list[str], max_priority: int | None = None
) -> float | None:
    """How long until the soonest queued job a `lease` with the same limits
    could take may run; negative if it already may. By the database's clock,
    which is the one that decides, and which the worker's may differ from."""
    row = conn.execute(
        """
        select extract(epoch from min(run_after) - now())::float as wait from job
        where status = 'queued' and kind = any(%s) and (%s::int is null or priority <= %s::int)
        """,
        [kinds, max_priority, max_priority],
    ).fetchone()
    return row["wait"] if row else None


def promote_due_tasks(conn: Conn, *, user_id: str | None = None, limit: int = 100) -> int:
    """Turn due tasks into jobs (db/017). As a workspace, pass its id."""
    row = conn.execute("select promote_due_tasks(%s, %s) as n", [user_id, limit]).fetchone()
    return row["n"] if row else 0


def get(conn: Conn, job_id: str, *, user_id: str) -> dict | None:
    return conn.execute(
        "select * from job where id = %s and user_id = %s", [job_id, user_id]
    ).fetchone()


def run_not_started(conn: Conn, *, user_id: str, kind: str, trigger_ref: str) -> bool:
    """Whether such a run is queued and no attempt has begun, so it will see
    whatever is saved now. No worker can begin it until this transaction ends:
    one that did would read the conversation without what is being saved."""
    return conn.execute(
        """
        select 1 from job j join agent_run r on r.job_id = j.id
        where j.user_id = %s and j.status = 'queued' and j.attempts = 0 and j.kind = %s
          and r.trigger_ref = %s
        limit 1 for share of j
        """,
        [user_id, kind, trigger_ref],
    ).fetchone() is not None


def promote_mail_checks(conn: Conn) -> int:
    """Queue a check of each mailbox that is due one (db/023)."""
    row = conn.execute("select promote_mail_checks() as n").fetchone()
    assert row is not None
    return row["n"]


def run_in_progress(
    conn: Conn, *, user_id: str, kind: str, trigger_ref: str | None
) -> str | None:
    """The run of a job of this kind, about this thing (None: the workspace as
    a whole), that is not finished. Hold a lock on the thing, or two callers
    can both find none."""
    row = conn.execute(
        """
        select r.id from job j join agent_run r on r.job_id = j.id
        where j.user_id = %s and j.status in ('queued', 'leased') and j.kind = %s
          and r.trigger_ref is not distinct from %s and r.id::text = j.payload->>'run_id'
        limit 1
        """,
        [user_id, kind, trigger_ref],
    ).fetchone()
    return row["id"] if row else None


def listed(conn: Conn, *, user_id: str, status: str, limit: int, offset: int) -> tuple[list[dict], int]:
    return page(
        conn,
        table="job",
        where="user_id = %(user_id)s and status = %(status)s",
        order_by="created_at desc, id",
        params={"user_id": user_id, "status": status},
        limit=limit,
        offset=offset,
        columns="id, kind, payload, status, attempts, max_attempts, last_error, "
        "run_after, finished_at, created_at",
    )


def retry_dead(conn: Conn, job_id: str, *, user_id: str, more_attempts: int) -> dict | None:
    """Send a dead job back to the queue with `more_attempts` to spend.
    None if it is not dead (or not this workspace's)."""
    return conn.execute(
        """
        update job set status = 'queued', run_after = now(), finished_at = null,
                       max_attempts = attempts + %s
        where id = %s and user_id = %s and status = 'dead'
        returning *
        """,
        [more_attempts, job_id, user_id],
    ).fetchone()
