"""What the ops page costs to draw, and what counting and logging add.

    PYTHONPATH=src python scripts/measure_ops.py

Fills one throwaway workspace with jobs, ledger rows and approvals on the local
database, times `ops.report()` over them, then deletes the workspace. Then
times a model call's bookkeeping with and without its count, and a request with
and without its log line. No model is asked. Refuses any database that is not
on this machine.
"""

from __future__ import annotations

import io
import logging
import os
import statistics
import time
import uuid

LOCAL = "postgresql://postgres:postgres@localhost:54322/postgres"
os.environ.setdefault("DATABASE_URL", LOCAL)

import psycopg  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from psycopg.types.json import Jsonb  # noqa: E402

from clockwork import logs, ops  # noqa: E402
from clockwork.config import settings  # noqa: E402

JOBS = (1_000, 100_000)
ROUNDS = 30
CALLS = 2_000


def median_ms(act, rounds: int) -> float:
    took = []
    for _ in range(rounds):
        started = time.perf_counter()
        act()
        took.append((time.perf_counter() - started) * 1000)
    return statistics.median(took)


def fill(db: psycopg.Connection, user: str, jobs: int) -> None:
    """Mostly finished work, as the table holds: one job in a thousand waiting
    or dead. A tenth as many approvals, and a ledger row per job."""
    db.execute(
        """
        insert into job (user_id, kind, status, attempts, priority, run_after, leased_at,
                         finished_at, last_error)
        select %s, 'measure', case when n %% 1000 = 0 then 'dead' when n %% 1000 = 1
                 then 'queued' else 'succeeded' end,
               1, case when n %% 2 = 0 then 10 else 100 end,
               now() - n * interval '5 seconds', now() - n * interval '5 seconds' + interval '1s',
               case when n %% 1000 = 1 then null else now() - n * interval '5 seconds' end,
               case when n %% 1000 = 0 then 'ValueError: measured' end
        from generate_series(1, %s) n
        """,
        [user, jobs],
    )
    db.execute(
        "insert into token_ledger (user_id, role, provider, model_id, requests, input_tokens, "
        "output_tokens, cost_usd) select %s, 'writer', 'groq', 'groq/measure', 1, 500, 500, 0 "
        "from generate_series(1, %s)",
        [user, jobs],
    )
    db.execute(
        "insert into approval (user_id, action_type, risk, status, created_at, decided_at) "
        "select %s, 'send_reply', 'high', 'rejected', now() - n * interval '1 minute', "
        "now() - n * interval '1 minute' + interval '30s' from generate_series(1, %s) n",
        [user, jobs // 10],
    )
    for table in ("job", "token_ledger", "approval"):
        db.execute(f"analyze {table}")


def report_cost(db: psycopg.Connection) -> None:
    for jobs in JOBS:
        user = str(db.execute("insert into account default values returning id").fetchone()["id"])
        try:
            fill(db, user, jobs)
            print(f"ops page, {jobs:>7,} jobs and ledger rows   "
                  f"{median_ms(ops.report, ROUNDS):7.1f} ms")
        finally:
            db.execute("delete from account where id = %s", [user])


def count_cost(db: psycopg.Connection) -> None:
    budget = f"measure/{uuid.uuid4()}"
    limits = Jsonb({"requests_minute": None, "tokens_minute": None,
                    "requests_day": None, "tokens_day": None})
    db.execute("insert into llm_budget (budget) values (%s)", [budget])
    settle = "select llm_settle(%s, %s, null, 0, 0, '{}', 0, false, false, 3, 30)"
    counted = (
        "with counted as (insert into ops_tally as t (hour, name, label, n) "
        "values (date_trunc('hour', now()), 'llm.served', %s, 1) "
        "on conflict (hour, name, label) do update set n = t.n + 1) " + settle
    )
    try:
        for label, statement, params in (
            ("settling a call, as before", settle, [budget, limits]),
            ("settling a call and counting it", counted, [budget, budget, limits]),
        ):
            print(f"{label:<44}{median_ms(lambda: db.execute(statement, params), CALLS):7.2f} ms")
    finally:
        db.execute("delete from llm_budget where budget = %s", [budget])
        db.execute("delete from ops_tally where label = %s", [budget])


def request_cost() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    for name, named in (("a request, as before", False), ("a request, named and logged", True)):
        app = FastAPI()

        @app.get("/health")
        def health() -> dict:
            return {}

        if named:
            app.add_middleware(logs.RequestLog)
        with TestClient(app) as http:
            print(f"{name:<44}{median_ms(lambda: http.get('/health'), CALLS):7.2f} ms")


def main() -> None:
    if settings.database_url != LOCAL:
        raise SystemExit("this measures the local database only")
    # The lines are made and formatted, and kept off the screen.
    handler = logging.StreamHandler(io.StringIO())
    handler.setFormatter(logs.JsonFormatter())
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)
    with psycopg.connect(LOCAL, autocommit=True, row_factory=dict_row) as db:
        report_cost(db)
        count_cost(db)
    request_cost()


if __name__ == "__main__":
    main()
