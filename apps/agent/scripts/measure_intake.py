"""What the public intake form costs when a stranger misuses it.

    PYTHONPATH=src python scripts/measure_intake.py [--real]

The api in this process, on the local database. Without `--real` no model is
asked: a burst of messages and one very large one are posted, and what was
accepted and saved is counted. With `--real`, one advertisement and one
genuine enquiry are posted and worked through with the free models whose keys
are in .env, to count the requests each costs. That spends about ten of the
day's requests.

Stop compose's `worker` first. Refuses any database that is not on this
machine.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

LOCAL = "postgresql://postgres:postgres@localhost:54322/postgres"
REAL = "--real" in sys.argv
os.environ.setdefault("DATABASE_URL", LOCAL)
if not REAL:
    os.environ.setdefault("GROQ_API_KEY", "none")

import psycopg  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
from rows import insert  # noqa: E402

from clockwork import worker  # noqa: E402
from clockwork.api import app  # noqa: E402
from clockwork.config import settings  # noqa: E402

BURST = 100

ADVERT = (
    "Hello website owner! We are a leading SEO agency and can put your site on page one "
    "of Google in 30 days. We offer high quality backlinks, guest posts and social media "
    "growth at unbeatable prices. Reply YES for our price list."
)
ENQUIRY = (
    "Hi Sam, we run a small design agency and our invoicing is still in spreadsheets. "
    "We'd like a React app with Stripe retainer billing within six weeks. Budget is "
    "around $5,000. Could you take this on?"
)


def workspace(db: psycopg.Connection) -> str:
    user = str(db.execute("insert into account default values returning id").fetchone()["id"])
    insert(db, "profile", user_id=user, name="Sam Rivers", skills="{React,Python}",
           rates={"hourly": 40, "currency": "USD"})
    return user


def form(message: str, n: int = 0) -> dict:
    return {
        "contact_name": "Dana", "contact_email": f"dana{n}@client.example", "message": message,
    }


def count(db: psycopg.Connection, table: str, user: str) -> int:
    return db.execute(f"select count(*) as n from {table} where user_id = %s", [user]).fetchone()["n"]


def burst(db: psycopg.Connection, http: TestClient) -> None:
    user = workspace(db)
    try:
        statuses: dict[int, int] = {}
        started = time.monotonic()
        for n in range(BURST):
            status = http.post(f"/intake/{user}", json=form(f"{ADVERT} ({n})", n)).status_code
            statuses[status] = statuses.get(status, 0) + 1
        took = time.monotonic() - started
        print(f"{BURST} messages from one address: answers {statuses}, {took:.1f}s")
        print(f"  saved: {count(db, 'thread', user)} conversations, {count(db, 'job', user)} jobs")
    finally:
        db.execute("delete from account where id = %s", [user])


def huge(db: psycopg.Connection, http: TestClient) -> None:
    user = workspace(db)
    try:
        response = http.post(f"/intake/{user}", json=form("x" * 1_000_000))
        kept = db.execute(
            "select coalesce(sum(length(body)), 0) as n from message where user_id = %s", [user]
        ).fetchone()["n"]
        print(f"a 1,000,000 character message: {response.status_code}, {kept} characters saved")
    finally:
        db.execute("delete from account where id = %s", [user])


def cost(db: psycopg.Connection, http: TestClient, what: str, message: str) -> None:
    user = workspace(db)
    try:
        assert http.post(f"/intake/{user}", json=form(message)).status_code == 202
        started = time.monotonic()
        worker.drain(600, user_id=user)
        took = time.monotonic() - started
        spent = db.execute(
            "select coalesce(sum(requests), 0) as requests, "
            "coalesce(sum(input_tokens + output_tokens), 0) as tokens, "
            "coalesce(string_agg(distinct model_id, ', '), '-') as models "
            "from token_ledger where user_id = %s",
            [user],
        ).fetchone()
        run = db.execute(
            "select status, outcome from agent_run where user_id = %s", [user]
        ).fetchone()
        print(
            f"{what}: {spent['requests']} model requests, {spent['tokens']} tokens, "
            f"{count(db, 'approval', user)} drafts, {count(db, 'deal', user)} deals, "
            f"{took:.1f}s ({spent['models']})"
        )
        print(f"  run {run['status']}: {run['outcome']}")
    finally:
        db.execute("delete from account where id = %s", [user])


def main() -> None:
    logging.basicConfig(level=logging.ERROR)
    if "localhost" not in settings.database_url and "127.0.0.1" not in settings.database_url:
        raise SystemExit("refusing to run against a database that is not on this machine")
    http = TestClient(app, raise_server_exceptions=False)
    with psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row) as db:
        # Each run starts with whole allowances, ours and the providers'.
        db.execute("delete from llm_budget")
        if REAL:
            cost(db, http, "an advertisement", ADVERT)
            cost(db, http, "a genuine enquiry", ENQUIRY)
        else:
            burst(db, http)
            huge(db, http)


if __name__ == "__main__":
    main()
