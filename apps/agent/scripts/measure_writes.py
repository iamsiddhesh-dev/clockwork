"""Latency and database round trips of the write routes, in process.

    PYTHONPATH=src python scripts/measure_writes.py [--n 20]

Creates a throwaway workspace in whatever database the settings point at,
runs each route against fresh rows, prints a table and deletes the workspace.
Every request carries an Idempotency-Key, as the web app's do. Then the jobs
those requests queued are run one at a time, for what the worker's half costs.
The one model call (chase now) is faked and answers at once, so its rows are
what the work costs around the model.

Round trips are counted as wire.py describes.
"""

from __future__ import annotations

import argparse
import statistics
import time
import uuid
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from rows import insert
from session import local_headers
from wire import RoundTrips

from clockwork import worker
from clockwork.api import app
from clockwork.config import settings


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    args = ap.parse_args()

    # A connection of its own for setting up rows, apart from the app's pool.
    db = psycopg.connect(
        settings.database_url, autocommit=True, row_factory=dict_row, prepare_threshold=None
    )
    def add(table: str, **row) -> str:
        return insert(db, table, **row)

    account = str(db.execute("insert into account default values returning id").fetchone()["id"])
    made = iter(range(10_000))

    def conversation() -> tuple[str, str]:
        thread = add("thread", user_id=account, channel="intake_form")
        return thread, add("deal", user_id=account, thread_id=thread)

    def card(action_type: str, **payload) -> str:
        return add("approval", user_id=account, action_type=action_type, risk="high", payload=payload)

    def approve_reply() -> str:
        thread, _ = conversation()
        return f"/approvals/{card('send_email', thread_id=thread, body='x')}/approve"

    def approve_quote() -> str:
        thread, deal = conversation()
        quote = add("quote", user_id=account, deal_id=deal, total=100)
        payload = {"quote_id": quote, "deal_id": deal, "thread_id": thread, "body": "x", "total": 100}
        return f"/approvals/{card('send_quote', **payload)}/approve"

    def invoice(deal: str, status: str, due_at: str = "2099-01-01T00:00:00Z") -> str:
        return add(
            "invoice", user_id=account, deal_id=deal, number=f"INV-{next(made)}", amount=100,
            status=status, due_at=due_at,
        )

    def approve_invoice() -> str:
        thread, deal = conversation()
        payload = {"invoice_id": invoice(deal, "draft"), "thread_id": thread, "body": "x"}
        return f"/approvals/{card('send_invoice', **payload)}/approve"

    def reject() -> str:
        return approve_reply().replace("/approve", "/reject")

    def accept_quote() -> str:
        _, deal = conversation()
        return f"/quotes/{add('quote', user_id=account, deal_id=deal, status='sent')}/accepted"

    def paid() -> str:
        _, deal = conversation()
        return f"/invoices/{invoice(deal, 'sent')}/paid"

    def chase_now() -> str:
        _, deal = conversation()
        return f"/invoices/{invoice(deal, 'sent', '2026-01-01T00:00:00Z')}/chase"

    add("profile", user_id=account, name="Measured")
    flows = [approve_reply, approve_quote, approve_invoice, reject, accept_quote, paid, chase_now]
    try:
        print("| action | status | round trips | p50 ms | p95 ms |")
        print("|---|---|---|---|---|")
        model = patch("clockwork.tools.money.invoke_model", return_value="A gentle reminder.")
        with TestClient(app, headers=local_headers(account)) as client, model:
            for flow in flows:
                paths = [flow() for _ in range(args.n)]
                client.post(flow())  # open the connections before timing
                times, status = [], set()
                with RoundTrips() as trips:
                    for path in paths:
                        trips.count = 0
                        t = time.perf_counter()
                        key = {"Idempotency-Key": uuid.uuid4().hex}
                        status.add(client.post(path, headers=key).status_code)
                        times.append((time.perf_counter() - t) * 1000)
                p95 = statistics.quantiles(times, n=20)[-1]
                name = flow.__name__.replace("_", " ")
                codes = ",".join(str(s) for s in sorted(status))
                print(
                    f"| {name} | {codes} | {trips.count} | {statistics.median(times):.0f} | {p95:.0f} |",
                    flush=True,
                )

            for kind in ("deliver_letter", "chase_invoice"):
                times = []
                with RoundTrips() as trips:
                    for _ in range(args.n):
                        job = worker._lease_next([kind], "measure", account, None)
                        trips.count = 0
                        t = time.perf_counter()
                        worker.run_one(job)
                        times.append((time.perf_counter() - t) * 1000)
                p95 = statistics.quantiles(times, n=20)[-1]
                print(f"| job: {kind} | | {trips.count} | {statistics.median(times):.0f} | {p95:.0f} |")
    finally:
        db.execute("delete from account where id = %s", [account])
        db.close()


if __name__ == "__main__":
    main()
