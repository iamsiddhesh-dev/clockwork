"""Warm latency and database round trips per GET route, in process.

    PYTHONPATH=src python scripts/baseline.py <account_id> [--n 30]

Runs the app with FastAPI's test client against whatever SUPABASE_URL points
at, and counts the outgoing http requests each route makes. No model calls.
"""

from __future__ import annotations

import argparse
import statistics
import time
from urllib.parse import urlparse

import httpx
from fastapi.testclient import TestClient

from clockwork.api import app
from clockwork.config import settings

ROUTES = [
    "/health",
    "/accounts/me",
    "/profile",
    "/clock",
    "/summary",
    "/overview",
    "/opportunities",
    "/opportunities/stats",
    "/approvals",
    "/threads",
    "/deals",
    "/quotes",
    "/invoices",
    "/runs",
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("account")
    ap.add_argument("--n", type=int, default=30)
    args = ap.parse_args()

    db_host = urlparse(settings.supabase_url).netloc
    calls = [0]
    send = httpx.Client.send

    def counting_send(self, request, *a, **kw):
        if request.url.netloc.decode() == db_host:
            calls[0] += 1
        return send(self, request, *a, **kw)

    httpx.Client.send = counting_send

    print("| route | status | db calls | p50 ms | p95 ms |")
    print("|---|---|---|---|---|")
    with TestClient(app, headers={"X-Clockwork-Account": args.account}) as c:
        c.get("/overview")  # open the connection before timing
        for route in ROUTES:
            times, status, per_request = [], 0, 0
            for _ in range(args.n):
                calls[0] = 0
                t = time.perf_counter()
                status = c.get(route).status_code
                times.append((time.perf_counter() - t) * 1000)
                per_request = calls[0]
            p95 = statistics.quantiles(times, n=20)[-1]
            print(f"| {route} | {status} | {per_request} | {statistics.median(times):.0f} | {p95:.0f} |")


if __name__ == "__main__":
    main()
