"""What the scheduler's own machinery costs, in process, with the work faked.

    PYTHONPATH=src python scripts/measure_scheduler.py [--n 20] [--due 3] [--route PATH]

Creates a throwaway workspace in whatever database the settings point at,
calls the scheduler's http entry point with nothing due and then with `--due`
follow-ups due, and deletes the workspace. The agent run each task would
start is replaced by a no-op, so the numbers are the queue's overhead alone:
finding, claiming and closing tasks. Round trips are counted as wire.py
describes.

`--route /tasks/tick` measured the scheduler before the job queue (the
"before" in docs/perf/jobs.md); the default is the worker's drain.
"""

from __future__ import annotations

import argparse
import statistics
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from rows import insert
from wire import RoundTrips

from clockwork.api import app
from clockwork.config import settings


def fake_run(trigger):
    return SimpleNamespace(id=None, status="completed", outcome="faked")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--due", type=int, default=3)
    ap.add_argument("--route", default="/internal/worker/drain")
    args = ap.parse_args()
    route = args.route

    db = psycopg.connect(
        settings.database_url, autocommit=True, row_factory=dict_row, prepare_threshold=None
    )
    # The entry point serves every workspace, and the fake would close any
    # other workspace's due task without running it.
    others = db.execute(
        "select count(*) n from task where status = 'pending' and due_at <= now() + interval '400 days'"
    ).fetchone()["n"]
    if others:
        raise SystemExit(f"{others} pending tasks in this database would be closed unrun; stopping")
    account = str(db.execute("insert into account default values returning id").fetchone()["id"])
    settings.cron_secret = "measure"
    http = TestClient(app)
    headers = {"Authorization": "Bearer measure"}

    def due_tasks(k: int) -> None:
        when = datetime.now(timezone.utc) - timedelta(hours=1)
        for _ in range(k):
            thread = insert(db, "thread", user_id=account, channel="intake_form")
            insert(
                db, "task", user_id=account, kind="follow_up", subject_type="thread",
                subject_id=thread, due_at=when, idempotency_key=f"m:{thread}",
            )

    def measure(label: str, k: int) -> None:
        ms, trips = [], []
        for _ in range(args.n):
            due_tasks(k)
            with RoundTrips() as rt, patch("clockwork.scheduler.run_agent", fake_run):
                start = time.perf_counter()
                r = http.post(route, headers=headers)
                ms.append((time.perf_counter() - start) * 1000)
            assert r.status_code == 200, r.text
            body = r.json()
            fired = body.get("ran", body.get("fired"))
            assert fired == (k if "ran" in body else min(k, 3)), body
            trips.append(rt.count)
            db.execute("update task set status = 'done' where user_id = %s", [account])
        print(
            f"| {label} | {statistics.median(trips):.0f} | "
            f"{statistics.median(ms):.1f} | {statistics.quantiles(ms, n=20)[18]:.1f} |"
        )

    try:
        http.post(route, headers=headers)  # warm the pool
        print(f"| {route} | round trips | p50 ms | p95 ms |\n|---|---|---|---|")
        measure("nothing due", 0)
        measure(f"{args.due} follow-ups due", args.due)
    finally:
        db.execute("delete from account where id = %s", [account])


if __name__ == "__main__":
    main()
