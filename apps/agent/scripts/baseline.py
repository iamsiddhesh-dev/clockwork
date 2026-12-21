"""Warm latency and database round trips per GET route, in process.

    PYTHONPATH=src python scripts/baseline.py <account_id> [--n 30]

Runs the app with FastAPI's test client against whatever database the settings
point at, and counts the round trips each route makes to it (see wire.py). No
model calls.
"""

from __future__ import annotations

import argparse
import statistics
import time

from fastapi.testclient import TestClient
from session import local_headers
from wire import RoundTrips

from clockwork.api import app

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
    "/sources",
    "/search?q=billing",
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("account")
    ap.add_argument("--n", type=int, default=30)
    args = ap.parse_args()

    print("| route | status | round trips | p50 ms | p95 ms |")
    print("|---|---|---|---|---|")
    headers = local_headers(args.account)
    with TestClient(app, headers=headers) as c, RoundTrips() as trips:
        c.get("/overview")  # open the connection before timing
        for route in ROUTES:
            times, status, per_request = [], 0, 0
            for _ in range(args.n):
                trips.count = 0
                t = time.perf_counter()
                status = c.get(route).status_code
                times.append((time.perf_counter() - t) * 1000)
                per_request = trips.count
            p95 = statistics.quantiles(times, n=20)[-1]
            print(
                f"| {route} | {status} | {per_request} | {statistics.median(times):.0f} | {p95:.0f} |",
                flush=True,
            )


if __name__ == "__main__":
    main()
