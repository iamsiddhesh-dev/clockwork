"""How many emails a client gets when the worker sending one dies.

    PYTHONPATH=src DATABASE_URL=postgresql://postgres:postgres@localhost:54322/postgres \
        python scripts/measure_mail.py

Real approvals and real jobs, against a Gmail faked in this process
(tests/fake_gmail.py). The worker is ended at each point around the send, its
lease runs out and another takes over, for two ways of sending:

- direct: call messages.send, then record it, which is what the outbox alone
  gives;
- draft: save a draft, record its id, send the draft (delivery.py).

Then what one letter costs in calls to Google and trips to
the database. Stop compose's `worker` first. Refuses any database that is not
on this machine.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import sys
from pathlib import Path
from unittest.mock import patch

LOCAL = "postgresql://postgres:postgres@localhost:54322/postgres"
os.environ.setdefault("DATABASE_URL", LOCAL)
os.environ.setdefault("GROQ_API_KEY", "none")

import httpx  # noqa: E402
import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
from rows import insert  # noqa: E402

from clockwork import delivery, letters, mailbox, worker  # noqa: E402
from clockwork.config import settings  # noqa: E402
from clockwork.db import as_user, connection, transaction  # noqa: E402
from clockwork.executor import execute_approval  # noqa: E402
from clockwork.repo import approvals, mailboxes, outbox  # noqa: E402
from tests.fake_gmail import Died, FakeGmail, connected_to  # noqa: E402


class DirectGmail(FakeGmail):
    """Also takes messages.send, and answers a search that lags behind."""

    def _answer(self, request: httpx.Request, call: str, last: str) -> httpx.Response:
        if call == "POST /messages/send":
            made = super()._answer(request_for_draft(request), "POST /drafts", last).json()
            return super()._answer(
                httpx.Request("POST", request.url, headers=request.headers, json=made),
                "POST /drafts/send", last,
            )
        return super()._answer(request, call, last)


def request_for_draft(request: httpx.Request) -> httpx.Request:
    return httpx.Request(
        "POST", request.url, headers=request.headers, json={"message": json.loads(request.content)}
    )


def send_direct(job, letter, box, *, wanted):
    mime = letters.compose(
        letter, user_id=job["user_id"], sent_from=letter["sent_from"], reply_to_id=None
    )
    raw = base64.urlsafe_b64encode(mime).decode()
    return box._call("POST", "/messages/send", "sending", json={"raw": raw})


def conversation(db: psycopg.Connection, user: str) -> str:
    return insert(
        db, "thread", user_id=user, contact_name="Dana", channel="intake_form",
        contact_email="dana@client.example",
    )


def approve(db: psycopg.Connection, user: str, thread: str) -> None:
    card = insert(
        db, "approval", user_id=user, action_type="send_email", risk="high",
        payload={"thread_id": thread, "body": "Hello"},
    )
    with as_user(user), transaction() as conn:
        execute_approval(conn, approvals.lock(conn, card, user_id=user))


def recover(db: psycopg.Connection, user: str) -> None:
    db.execute(
        "update job set lease_until = now() - interval '1 second' "
        "where user_id = %s and status = 'leased'", [user],
    )
    worker.drain(600, user_id=user)


def emails_after_dying(db: psycopg.Connection, user: str, send, where: str) -> int:
    fake = DirectGmail()
    final = "POST /drafts/send" if send is None else "POST /messages/send"
    with connected_to(fake):
        with as_user(user), connection() as conn:
            mailboxes.save(
                conn, user_id=user, email=fake.address,
                refresh_token=mailbox._seal("gmail", user, "refresh"),
            )
        approve(db, user, conversation(db, user))
        with patch.object(delivery, "_send_by_gmail", send or delivery._send_by_gmail):
            try:
                if where == "before the send":
                    fake.next[final] = ("before", Died())
                    worker.drain(600, user_id=user)
                elif where == "after it, before the answer":
                    fake.next[final] = ("after", Died())
                    worker.drain(600, user_id=user)
                else:
                    with patch.object(outbox, "mark_sent", side_effect=Died()):
                        worker.drain(600, user_id=user)
            except Died:
                recover(db, user)
    return len(fake.sent)


def cost_of_one(db: psycopg.Connection, user: str) -> None:
    fake = FakeGmail()
    trips = 0
    real = psycopg.Connection.execute

    def counted(self, *a, **kw):
        nonlocal trips
        trips += self is not db
        return real(self, *a, **kw)

    with connected_to(fake):
        with as_user(user), connection() as conn:
            mailboxes.save(
                conn, user_id=user, email=fake.address,
                refresh_token=mailbox._seal("gmail", user, "refresh"),
            )
        thread = conversation(db, user)
        for what in ("first letter", "answer on its thread"):
            approve(db, user, thread)
            fake.calls.clear()
            trips = 0
            with patch.object(psycopg.Connection, "execute", counted):
                worker.drain(600, user_id=user)
            print(f"  {what}: {len(fake.calls)} calls to google, {trips} statements  {fake.calls}")
        db.execute("delete from mailbox where user_id = %s", [user])
        approve(db, user, thread)
        trips = 0
        with patch.object(psycopg.Connection, "execute", counted):
            worker.drain(600, user_id=user)
        print(f"  recorded, not sent: 0 calls to google, {trips} statements")


def main() -> None:
    if "localhost" not in settings.database_url and "127.0.0.1" not in settings.database_url:
        sys.exit("refusing: DATABASE_URL is not on this machine")
    logging.disable(logging.CRITICAL)
    db = psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row)
    ways = {"direct": send_direct, "draft": None}
    points = ("before the send", "after it, before the answer", "after the answer, before recording it")
    print("emails the client got, by where the worker died")
    for where in points:
        got = {}
        for name, send in ways.items():
            user = str(db.execute("insert into account default values returning id").fetchone()["id"])
            try:
                got[name] = emails_after_dying(db, user, send, where)
            finally:
                db.execute("delete from account where id = %s", [user])
        print(f"  {where}: {got}")
    user = str(db.execute("insert into account default values returning id").fetchone()["id"])
    try:
        print("one delivery")
        cost_of_one(db, user)
    finally:
        db.execute("delete from account where id = %s", [user])


if __name__ == "__main__":
    main()
