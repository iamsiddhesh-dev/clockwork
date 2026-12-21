"""The job queue's queries on a large table: plans and timings.

    PYTHONPATH=src python scripts/explain_jobs.py [--finished 200000]

Fills a throwaway workspace with `--finished` succeeded jobs, a tenth as many
dead ones, some queued for later and a few runnable, then EXPLAIN ANALYZEs
each query the worker sends, inside a transaction that is rolled back, and
deletes the workspace. Local stack only: it writes a lot of rows.
"""

from __future__ import annotations

import argparse
import statistics
import time

import psycopg
from psycopg.rows import dict_row

from clockwork.config import settings

QUERIES = {
    "lease (1 of any kind)": """
        with picked as materialized (
            select id from job
            where status = 'queued' and run_after <= now() and kind = any(%(kinds)s)
              and (%(user_id)s::uuid is null or user_id = %(user_id)s::uuid)
            order by priority, run_after, id limit 1 for update skip locked
        )
        update job j set status = 'leased', attempts = j.attempts + 1, leased_by = 'x',
            leased_at = now(), lease_until = now() + interval '30 seconds'
        from picked where j.id = picked.id returning j.id
    """,
    "reap": """
        update job set status = 'queued', lease_until = null
        where status = 'leased' and lease_until < now() returning id
    """,
    "durations (p95 of last 100, per kind)": """
        select k.kind, count(d.seconds), percentile_cont(0.95) within group (order by d.seconds)
        from unnest(%(kinds)s::text[]) as k(kind)
        cross join lateral (
            select extract(epoch from finished_at - leased_at) as seconds from job
            where status = 'succeeded' and kind = k.kind order by finished_at desc limit 100
        ) d group by k.kind
    """,
    "forget finished (one batch)": """
        delete from job where id in (
            select id from job
            where status = 'succeeded' and finished_at < now() - interval '14 days' limit 500)
    """,
    "work waiting (pg_cron's gate)": "select job_work_waiting()",
    "promote due tasks": "select promote_due_tasks()",
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--finished", type=int, default=200_000)
    ap.add_argument("--n", type=int, default=20)
    args = ap.parse_args()
    if "localhost" not in settings.database_url and "@db:" not in settings.database_url:
        raise SystemExit("local stack only")

    db = psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row)
    user = str(db.execute("insert into account default values returning id").fetchone()["id"])
    try:
        seed = [
            """
            insert into job (user_id, kind, status, attempts, leased_at, finished_at, created_at)
            select %(u)s, case when g %% 3 = 0 then 'payment_check' else 'scheduled_run' end,
                   'succeeded', 1, t - interval '20 seconds', t, t - interval '20 seconds'
            from generate_series(1, %(n)s) g,
                 lateral (select now() - (g %% 40) * interval '1 day' as t) x
            """,
            """
            insert into job (user_id, kind, status, attempts, finished_at, last_error)
            select %(u)s, 'scheduled_run', 'dead', 5, now() - g * interval '1 minute', 'x'
            from generate_series(1, %(n)s / 10) g
            """,
            """
            insert into job (user_id, kind, run_after)
            select %(u)s, 'scheduled_run', now() + g * interval '1 minute'
            from generate_series(1, 5000) g
            """,
            "insert into job (user_id, kind) select %(u)s, 'scheduled_run' from generate_series(1, 50)",
        ]
        for statement in seed:
            db.execute(statement, {"u": user, "n": args.finished})
        db.execute("analyze job")
        total = db.execute("select count(*) as n from job").fetchone()["n"]
        print(f"job rows: {total}\n")
        params = {"kinds": ["scheduled_run", "payment_check"], "user_id": None}
        print("| query | p50 ms | p95 ms | plan |\n|---|---|---|---|")
        for name, query in QUERIES.items():
            ms = []
            plan = ""
            for i in range(args.n):
                with db.transaction(force_rollback=True):
                    start = time.perf_counter()
                    db.execute(query, params)
                    ms.append((time.perf_counter() - start) * 1000)
                    if i == 0:
                        rows = db.execute("explain " + query, params).fetchall()
                        plan = " / ".join(
                            r["QUERY PLAN"].strip().split("  (")[0]
                            for r in rows
                            if "Scan" in r["QUERY PLAN"]
                        )
            print(
                f"| {name} | {statistics.median(ms):.2f} | "
                f"{statistics.quantiles(ms, n=20)[18]:.2f} | {plan} |"
            )
    finally:
        db.execute("delete from account where id = %s", [user])


if __name__ == "__main__":
    main()
