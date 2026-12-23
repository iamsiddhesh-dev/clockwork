"""What the api writes to its log while one message comes in and one job dies.

    PYTHONPATH=src python scripts/measure_logs.py

Starts the api as its own process against the local database, with every
model refused before it is asked, posts one message to the intake form, queues
one job that cannot succeed, drains, and reads back what the process wrote.
Then counts which lines can be tied to the request, the run and the job.

Stop compose's `worker` first. Refuses any database that is not on this
machine.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

sys.path[:0] = [str(Path(__file__).parent)]
from rows import insert  # noqa: E402

LOCAL = "postgresql://postgres:postgres@localhost:54322/postgres"
AGENT = Path(__file__).resolve().parents[1]
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
SECRET = "local-measuring-only"

ENV = os.environ | {
    "PYTHONPATH": "src",
    "DATABASE_URL": LOCAL,
    "CRON_SECRET": SECRET,
    "GROQ_API_KEY": "none",
    "LLM_FORCE_429": "groq,gemini,openrouter",
    # Empty, so nothing in .env reaches a service from here.
    "TURNSTILE_SITE_KEY": "",
    "TURNSTILE_SECRET_KEY": "",
    "GOOGLE_CLIENT_ID": "",
    "GOOGLE_CLIENT_SECRET": "",
    "SENTRY_DSN": "",
    "PYTHONUNBUFFERED": "1",
}


def wait_until_up() -> None:
    deadline = time.monotonic() + 30
    while True:
        try:
            httpx.get(f"{BASE}/health", timeout=1).raise_for_status()
            return
        except httpx.HTTPError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)


def scenario(db: psycopg.Connection) -> dict:
    user = str(db.execute("insert into account default values returning id").fetchone()["id"])
    insert(db, "profile", user_id=user, name="Sam Rivers", skills="{React,Python}")
    sent = httpx.post(f"{BASE}/intake/{user}", json={
        "contact_name": "Dana", "contact_email": "dana@client.example",
        "message": "Could you build us a small booking page next month?",
    })
    sent.raise_for_status()
    run = sent.json()["run_id"]
    queued = str(db.execute("select job_id from agent_run where id = %s", [run]).fetchone()["job_id"])
    doomed = str(db.execute(
        "insert into job (user_id, kind, payload) values (%s, 'chase_invoice', %s) returning id",
        [user, Jsonb({"invoice_id": "00000000-0000-0000-0000-000000000000"})],
    ).fetchone()["id"])
    httpx.post(
        f"{BASE}/internal/worker/drain", headers={"Authorization": f"Bearer {SECRET}"}, timeout=120
    ).raise_for_status()
    return {
        "user": user, "run": run, "queued": queued, "doomed": doomed,
        "request": sent.headers.get("x-request-id"),
    }


def report(lines: list[str], ids: dict) -> None:
    parsed = []
    for line in lines:
        try:
            parsed.append(json.loads(line))
        except ValueError:
            parsed.append(None)
    fields = [p for p in parsed if isinstance(p, dict)]
    print(f"lines written                          {len(lines)}")
    print(f"  that are json                        {len(fields)}")
    for name in ("request_id", "run_id", "job_id"):
        print(f"  with a {name:<30} {sum(1 for p in fields if p.get(name))}")
    for label, value in (
        ("naming the message's run", ids["run"]),
        ("naming the message's job", ids["queued"]),
        ("naming the job that died", ids["doomed"]),
        ("naming the message's request", ids["request"]),
    ):
        print(f"  {label:<36} {sum(1 for line in lines if value and value in line)}")
    print()
    for line in lines:
        print("   ", line[:220])


def main() -> None:
    if os.environ.get("DATABASE_URL", LOCAL) != LOCAL:
        raise SystemExit("this measures the local database only")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--port", str(PORT)],
        cwd=AGENT, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    ids = None
    try:
        with psycopg.connect(LOCAL, autocommit=True, row_factory=dict_row) as db:
            db.execute("delete from llm_budget where budget like 'intake/%%'")
            wait_until_up()
            try:
                ids = scenario(db)
            finally:
                if ids:
                    db.execute("delete from account where id = %s", [ids["user"]])
    finally:
        server.terminate()
        output, _ = server.communicate(timeout=20)
    report([line for line in output.splitlines() if line.strip()], ids)


if __name__ == "__main__":
    main()
