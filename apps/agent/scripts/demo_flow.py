"""Drive the demo flow over http and time each step.

    python scripts/demo_flow.py [--api http://localhost:8000]

Creates a throwaway workspace, runs onboarding (kickoff), then lists what the
agent produced. Prints one line per step: status, seconds, short detail.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid

import httpx

PROFILE = {
    "name": "Demo Freelancer",
    "title": "Full-stack developer",
    "email": "demo@example.com",
    "skills": ["python", "fastapi", "react", "postgres", "next.js"],
    "years_experience": 6,
    "min_project_budget": 500,
    "availability_hours": 25,
    "rates": {"hourly": 60},
    "positioning": "I build and ship small web products for early teams.",
    "payment_terms": "net 14",
    "timezone": "Asia/Kolkata",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--keep", action="store_true", help="do not delete the workspace")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # windows consoles default to cp1252
    results: list[dict] = []
    with httpx.Client(base_url=args.api, timeout=300) as c:

        def step(name: str, method: str, path: str, **kw):
            t = time.perf_counter()
            try:
                r = c.request(method, path, **kw)
                dt = time.perf_counter() - t
                detail = r.text[:160].replace("\n", " ")
                print(f"{r.status_code} {dt:6.2f}s {name}: {detail}")
                results.append({"step": name, "status": r.status_code, "seconds": round(dt, 3)})
                return r
            except httpx.HTTPError as e:
                dt = time.perf_counter() - t
                print(f"ERR {dt:6.2f}s {name}: {e!r}")
                results.append({"step": name, "status": "error", "seconds": round(dt, 3)})
                return None

        r = step("create account", "POST", "/accounts")
        if not r or r.status_code != 200:
            return 1
        c.headers["X-Clockwork-Account"] = r.json()["account_id"]
        step("save profile", "PUT", "/profile", json={**PROFILE, "email": f"demo-{uuid.uuid4().hex[:8]}@example.com"})
        step("kickoff", "POST", "/kickoff", json={})
        for name, path in [
            ("opportunities", "/opportunities"),
            ("approvals", "/approvals"),
            ("overview", "/overview"),
            ("runs", "/runs"),
            ("threads", "/threads"),
        ]:
            step(name, "GET", path)
        if not args.keep:
            step("delete account", "DELETE", "/accounts/me")
        else:
            print("kept account", c.headers["X-Clockwork-Account"])
    print(json.dumps(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
