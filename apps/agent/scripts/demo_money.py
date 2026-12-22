"""Continue the demo flow: approve drafts, quote, accept, invoice, chase after +7 days.

    CLOCKWORK_TOKEN=<access token> python scripts/demo_money.py <deal_id>

The quote and the deliveries are background jobs, so a worker must be running.
"""

from __future__ import annotations

import sys
import time

import httpx
from session import anonymous_sign_in, wait_for_run


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # windows consoles default to cp1252
    deal = sys.argv[1]
    headers = {"Authorization": f"Bearer {anonymous_sign_in()[1]}"}
    with httpx.Client(base_url="http://localhost:8000", timeout=300, headers=headers) as c:

        def step(name: str, method: str, path: str, **kw):
            t = time.perf_counter()
            r = c.request(method, path, **kw)
            print(f"{r.status_code} {time.perf_counter() - t:6.2f}s {name}: {r.text[:300]}")
            return r

        def approve_pending():
            for a in c.get("/approvals").json():
                step(f"approve {a['action_type']}", "POST", f"/approvals/{a['id']}/approve", json={})

        approve_pending()
        if not c.get("/quotes").json():
            run = wait_for_run(c, step("draft quote", "POST", f"/deals/{deal}/quote", json={}))
            print(f"    {run['status']}: {run['outcome']}")
        approve_pending()
        quotes = step("quotes", "GET", "/quotes").json()
        if not quotes:
            return 1
        quote = quotes[0]["id"]
        step("accept quote", "POST", f"/quotes/{quote}/accepted", json={})
        approve_pending()
        step("invoice", "POST", f"/quotes/{quote}/invoice", json={})
        approve_pending()
        step("invoices", "GET", "/invoices")
        step("advance 30 days", "POST", "/clock/advance", json={"days": 30})
        time.sleep(75)  # the local scheduler polls every 30s
        step("approvals after tick", "GET", "/approvals")
        step("invoices after tick", "GET", "/invoices")
        step("reset clock", "POST", "/clock/reset")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
