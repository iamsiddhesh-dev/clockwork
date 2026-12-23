"""Workspaces for a load test, and their ids handed to fake.py.

Run inside the load stack (run.py does). Each conversation has one message and
a deal, and a test writes to each at most once, so that every run reads a
conversation of the same size.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rows import insert  # noqa: E402

WORKSPACES = int(os.environ.get("WORKSPACES", "20"))
THREADS = int(os.environ.get("THREADS", "50"))


def main() -> None:
    targets = []
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True, row_factory=dict_row) as db:
        for n in range(WORKSPACES):
            with db.transaction():
                user = str(
                    db.execute("insert into account default values returning id").fetchone()["id"]
                )
                insert(db, "profile", user_id=user, name=f"Load {n}", skills="{React,Python}",
                       rates={"hourly": 40, "currency": "USD"})
                threads = []
                for t in range(THREADS):
                    thread = insert(
                        db, "thread", user_id=user, contact_name=f"Client {t}",
                        contact_email=f"client{t}@client.example", channel="intake_form",
                    )
                    insert(db, "message", user_id=user, thread_id=thread, direction="inbound",
                           body="We need a booking page for our studio, with card payments.")
                    insert(db, "deal", user_id=user, thread_id=thread)
                    threads.append(thread)
                targets.append({"user_id": user, "threads": threads})
        db.execute("analyze")
    httpx.put(f"{os.environ['FAKE_URL']}/targets", json=targets).raise_for_status()
    print(f"{WORKSPACES} workspaces, {THREADS} conversations each")


if __name__ == "__main__":
    main()
