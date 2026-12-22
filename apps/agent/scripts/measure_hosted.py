"""Click to done on the hosted app, for approve and chase.

    python scripts/measure_hosted.py https://<api host> [--approvals 10] [--chases 4]

Signs in anonymously, fills that workspace with made-up rows (straight into
DATABASE_URL from .env, so the api is not warmed up first), then does what the
web app does: post with an Idempotency-Key, follow the run's event stream to
its end. The queue's own times come from the job rows. The workspace and its
sign-in are deleted at the end, whatever happened.

Each chase is a real model call. Approving transmits nothing (delivery.py).
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import psycopg
from dotenv import dotenv_values
from psycopg.rows import dict_row
from rows import insert
from session import ENV_FILE, anonymous_sign_in


def follow(api: httpx.Client, run_id: str, deadline: float) -> dict:
    while time.perf_counter() < deadline:
        with api.stream("GET", f"/runs/{run_id}/events") as res:
            res.raise_for_status()
            finished = False
            for line in res.iter_lines():
                if line == "event: run":
                    finished = True
                elif finished and line.startswith("data: "):
                    return json.loads(line[6:])
        time.sleep(1)
    raise SystemExit(f"run {run_id} did not finish in time")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("api")
    ap.add_argument("--approvals", type=int, default=10)
    ap.add_argument("--chases", type=int, default=4)
    args = ap.parse_args()

    db = psycopg.connect(
        dotenv_values(ENV_FILE)["DATABASE_URL"], autocommit=True, row_factory=dict_row,
        prepare_threshold=None,
    )
    account, token = anonymous_sign_in()
    print("workspace", account, flush=True)
    api = httpx.Client(
        base_url=args.api, timeout=120, headers={"Authorization": f"Bearer {token}"}
    )

    def add(table: str, **row) -> str:
        return insert(db, table, user_id=account, **row)

    def card() -> str:
        thread = add("thread", channel="intake_form")
        add("deal", thread_id=thread)
        payload = {"thread_id": thread, "body": "Made-up reply, for timing."}
        return add("approval", action_type="send_email", risk="high", payload=payload)

    def overdue(n: int) -> str:
        thread = add("thread", channel="intake_form")
        deal = add("deal", thread_id=thread)
        return add(
            "invoice", deal_id=deal, number=f"INV-TIMING-{n}", amount=100, status="sent",
            due_at="2026-12-12T00:00:00Z",
        )

    def click(name: str, path: str) -> dict:
        key, start = uuid.uuid4().hex, time.perf_counter()
        res = api.post(path, headers={"Idempotency-Key": key})
        answered = time.perf_counter() - start
        if res.status_code != 202:
            raise SystemExit(f"{name}: {res.status_code} {res.text[:300]}")
        run = follow(api, res.json()["run_id"], start + 110)
        done = time.perf_counter() - start
        job = db.execute(
            "select extract(epoch from leased_at - created_at)::float as pickup,"
            " extract(epoch from finished_at - leased_at)::float as work, attempts, status"
            " from job where user_id = %s and payload->>'run_id' = %s",
            [account, run["id"]],
        ).fetchone()
        row = {"answered": answered, "pickup": job["pickup"], "work": job["work"], "done": done}
        print(
            f"| {name} | " + " | ".join(f"{v:.2f}" for v in row.values())
            + f" | {run['status']}, {job['status']}, attempt {job['attempts']} | {run.get('outcome')} |",
            flush=True,
        )
        return row

    def summary(name: str, rows: list[dict]) -> None:
        for column in ("answered", "pickup", "work", "done"):
            values = [r[column] for r in rows]
            print(f"{name} {column}: p50 {statistics.median(values):.2f} max {max(values):.2f} (n={len(values)})")

    try:
        db.execute("insert into account (id) values (%s) on conflict do nothing", [account])
        add("profile", name="Timing Check")
        cards = [card() for _ in range(args.approvals + 2)]
        invoices = [overdue(n) for n in range(args.chases + 1)]

        print("| click | answered s | pickup s | work s | done s | ended | outcome |")
        print("|---|---|---|---|---|---|---|")
        click("approve, first request", f"/approvals/{cards[0]}/approve")
        click("chase, first model call", f"/invoices/{invoices[0]}/chase")
        approvals = [click("approve", f"/approvals/{c}/approve") for c in cards[1:-1]]
        chases = [click("chase", f"/invoices/{i}/chase") for i in invoices[1:]]
        summary("approve", approvals)
        summary("chase", chases)

        # A double click: the same key twice at once, then once more.
        key = {"Idempotency-Key": uuid.uuid4().hex}
        path = f"/approvals/{cards[-1]}/approve"
        with ThreadPoolExecutor(2) as pool:
            both = list(pool.map(lambda _: api.post(path, headers=key), range(2)))
        again = api.post(path, headers=key)
        answers = [*both, again]
        follow(api, again.json()["run_id"], time.perf_counter() + 60)
        letters = db.execute(
            "select count(*) as n from outbox where approval_id = %s", [cards[-1]]
        ).fetchone()["n"]
        print(
            "same key three times:", [r.status_code for r in answers],
            "replayed:", [r.headers.get("idempotency-replayed") for r in answers],
            "runs:", len({r.json()["run_id"] for r in answers}), "letters:", letters,
        )
    finally:
        try:
            print("delete through the api:", api.delete("/accounts/me").status_code)
        finally:
            left = db.execute(
                "select (select count(*) from account where id = %(id)s) as workspaces,"
                " (select count(*) from auth.users where id = %(id)s) as sign_ins",
                {"id": account},
            ).fetchone()
            print("left behind:", left)


if __name__ == "__main__":
    main()
