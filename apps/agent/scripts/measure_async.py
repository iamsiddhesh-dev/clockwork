"""How long each slow route holds its caller, and how long the work takes.

    PYTHONPATH=src DATABASE_URL=postgresql://postgres:postgres@localhost:54322/postgres \
        python scripts/measure_async.py

In process, against the local database, with real models (the keys in .env),
real job boards and a real GitHub read. Creates a throwaway workspace with a
made-up freelancer, clicks through the routes once in the order a person
would, and deletes it. A route that answers 202 is then drained here, so
"done" is the whole wait either way.

Refuses any database that is not on this machine.
"""

from __future__ import annotations

import time
import uuid

import psycopg
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from rows import insert
from session import local_headers
from wire import RoundTrips

from clockwork import worker
from clockwork.api import app
from clockwork.config import settings

PROFILE = {
    "name": "Sam Rivera",
    "title": "Full-stack developer",
    "skills": ["Python", "TypeScript", "React", "PostgreSQL", "FastAPI"],
    "years_experience": 5,
    "rates": {"hourly": 60, "currency": "USD"},
    "availability_hours": 25,
    "positioning": "I build and fix web apps for small teams.",
    "portfolio": [
        {"title": "Billing service", "summary": "Stripe subscriptions for 400 customers."}
    ],
}


def main() -> None:
    if not any(host in settings.database_url for host in ("@localhost", "@127.0.0.1")):
        raise SystemExit("point DATABASE_URL at the local stack")
    import litellm  # noqa: F401  (its first import takes seconds; not what is measured)

    db = psycopg.connect(
        settings.database_url, autocommit=True, row_factory=dict_row, prepare_threshold=None
    )
    account = str(db.execute("insert into account default values returning id").fetchone()["id"])

    def conversation() -> tuple[str, str]:
        thread = insert(db, "thread", user_id=account, channel="intake_form", contact_name="Dana")
        insert(
            db, "message", user_id=account, thread_id=thread, direction="inbound",
            body="Our client portal is slow and we need Stripe invoicing added. "
            "Budget around $3k, within a month.",
        )
        return thread, insert(db, "deal", user_id=account, thread_id=thread, intent="client portal")

    def best_lead() -> str:
        row = db.execute(
            "select id from opportunity where user_id = %s and status = 'scored' "
            "and link_status not in ('gone', 'closed') order by fit_score desc, id limit 1",
            [account],
        ).fetchone()
        if row is None:
            raise RuntimeError("nothing was scored, so there is nothing to pitch")
        return str(row["id"])

    quote_deal = conversation()[1]
    reply_thread = conversation()[0]
    clicks = [
        ("fetch leads", lambda: ("/opportunities/sync", None)),
        ("check links", lambda: ("/opportunities/verify", {"limit": 40, "force": True})),
        ("score 10", lambda: ("/opportunities/score", {"limit": 10})),
        ("draft a pitch", lambda: (f"/opportunities/{best_lead()}/pitch", None)),
        ("read my links", lambda: ("/profile/import", {"github": "octocat"})),
        ("draft a quote", lambda: (f"/deals/{quote_deal}/quote", None)),
        ("log a reply", lambda: (f"/threads/{reply_thread}/messages", {"body": "Can you start Monday?"})),
        (
            "intake form",
            lambda: (
                f"/intake/{account}",
                {
                    "contact_name": "Priya",
                    "contact_email": "priya@example.com",
                    "message": "We need a booking page with card payments for our studio.",
                },
            ),
        ),
    ]

    try:
        print("| click | status | answered s | done s | request round trips | run |")
        print("|---|---|---|---|---|---|")
        with TestClient(app, headers=local_headers(account), raise_server_exceptions=False) as client:
            client.put("/profile", json=PROFILE).raise_for_status()
            for name, make in clicks:
                try:
                    path, body = make()
                    with RoundTrips() as trips:
                        t = time.perf_counter()
                        res = client.post(path, json=body, headers={"Idempotency-Key": uuid.uuid4().hex})
                        answered = time.perf_counter() - t
                    run = "-"
                    if res.status_code == 202:
                        worker.drain(600, user_id=account)
                        row = db.execute(
                            "select status, error from agent_run where id = %s", [res.json()["run_id"]]
                        ).fetchone()
                        run = row["status"] if row["status"] == "completed" else f"{row['status']}: {row['error']}"
                    elif res.status_code >= 400:
                        run = res.text[:160]
                    done = time.perf_counter() - t
                    print(
                        f"| {name} | {res.status_code} | {answered:.2f} | {done:.2f} "
                        f"| {trips.count} | {run[:160]} |",
                        flush=True,
                    )
                except Exception as exc:
                    print(f"| {name} | error | | | | {type(exc).__name__}: {str(exc)[:160]} |", flush=True)
    finally:
        db.execute("delete from account where id = %s", [account])
        db.close()


if __name__ == "__main__":
    main()
