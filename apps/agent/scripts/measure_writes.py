"""Latency and database round trips of the write routes, in process.

    PYTHONPATH=src python scripts/measure_writes.py [--n 20]

Creates a throwaway workspace in whatever database the settings point at,
runs each route against fresh rows, prints a table and deletes the workspace.
No model calls.

A round trip is one REST request or one exchange on a postgres connection,
so BEGIN, COMMIT and the pool's connection check all count.
"""

from __future__ import annotations

import argparse
import statistics
import time
from urllib.parse import urlparse

import httpx
import psycopg
from fastapi.testclient import TestClient

from clockwork.api import app
from clockwork.config import settings
from clockwork.db import get_client


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    args = ap.parse_args()

    rest = get_client()
    rest_host = urlparse(settings.supabase_url).netloc
    trips = [0]
    send, wait = httpx.Client.send, psycopg.Connection.wait

    def counting_send(self, request, *a, **kw):
        if request.url.netloc.decode() == rest_host:
            trips[0] += 1
        return send(self, request, *a, **kw)

    def counting_wait(self, *a, **kw):
        trips[0] += 1
        return wait(self, *a, **kw)

    def add(table: str, **row) -> str:
        return rest.table(table).insert(row).execute().data[0]["id"]

    account = add("account")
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

    def invoice(deal: str, status: str) -> str:
        return add(
            "invoice", user_id=account, deal_id=deal, number=f"INV-{next(made)}", amount=100,
            status=status, due_at="2099-01-01T00:00:00Z",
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

    flows = [approve_reply, approve_quote, approve_invoice, reject, accept_quote, paid]
    try:
        print("| action | status | round trips | p50 ms | p95 ms |")
        print("|---|---|---|---|---|")
        with TestClient(app, headers={"X-Clockwork-Account": account}) as client:
            for flow in flows:
                paths = [flow() for _ in range(args.n)]
                client.post(flow())  # open the connections before timing
                httpx.Client.send, psycopg.Connection.wait = counting_send, counting_wait
                times, status = [], set()
                for path in paths:
                    trips[0] = 0
                    t = time.perf_counter()
                    status.add(client.post(path).status_code)
                    times.append((time.perf_counter() - t) * 1000)
                httpx.Client.send, psycopg.Connection.wait = send, wait
                p95 = statistics.quantiles(times, n=20)[-1]
                name = flow.__name__.replace("_", " ")
                codes = ",".join(str(s) for s in sorted(status))
                print(
                    f"| {name} | {codes} | {trips[0]} | {statistics.median(times):.0f} | {p95:.0f} |",
                    flush=True,
                )
    finally:
        rest.table("account").delete().eq("id", account).execute()


if __name__ == "__main__":
    main()
