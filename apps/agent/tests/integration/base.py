"""Shared setup for tests that run the api against a real postgres.

    docker compose run --rm migrate
    DB_TESTS=1 PYTHONPATH=src python -m unittest discover -s tests -t .

Each test gets its own workspaces and deletes them afterwards, so a stack
that already holds data is left as it was.

Stop compose's `worker` first (`docker compose stop worker`). It would take
the tests' due tasks and run them for real, with the model keys in .env, so
the tests refuse to start while one is listening.
"""

import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from clockwork import worker
from clockwork.api import app
from clockwork.db import as_user, connection
from clockwork.repo import jobs
from tests import DB_TESTS, LOCAL_DATABASE_URL, tokens

READY_SECONDS = 30


def _no_worker_listening(conn: psycopg.Connection) -> None:
    listening = conn.execute(
        "select count(*) from pg_stat_activity "
        "where datname = current_database() and query ilike 'listen%clockwork_job%'"
    ).fetchone()
    if listening and listening[0]:
        raise RuntimeError(
            "a worker is listening on this database and would run the tests' jobs "
            "for real: docker compose stop worker"
        )


def _wait_for_stack() -> None:
    deadline = time.monotonic() + READY_SECONDS
    while True:
        try:
            with psycopg.connect(LOCAL_DATABASE_URL, connect_timeout=2) as conn:
                conn.execute("select 1 from account limit 1")
                _no_worker_listening(conn)
            return
        except psycopg.Error as exc:
            if time.monotonic() > deadline:
                raise RuntimeError(f"local stack is not ready: {exc!r}") from exc
        time.sleep(0.5)


@unittest.skipUnless(DB_TESTS, "set DB_TESTS=1 with the compose stack running")
class DatabaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _wait_for_stack()
        tokens.install()
        cls.db = psycopg.connect(LOCAL_DATABASE_URL, autocommit=True, row_factory=dict_row)
        cls.addClassCleanup(cls.db.close)
        # No `with`, so the app's lifespan (the 30s background timer) never starts.
        cls.http = TestClient(app, raise_server_exceptions=False)

    def setUp(self):
        # Every test posts to the intake form from the same address.
        self.db.execute("delete from llm_budget where budget like 'intake/%%'")
        self.me = self.workspace()
        self.other = self.workspace()

    # ── rows ────────────────────────────────────────────────────────────

    def insert(self, table: str, **values) -> str:
        cols = ", ".join(values)
        marks = ", ".join(["%s"] * len(values))
        params = [Jsonb(v) if isinstance(v, (dict, list)) else v for v in values.values()]
        row = self.db.execute(
            f"insert into {table} ({cols}) values ({marks}) returning id", params
        ).fetchone()
        return str(row["id"])

    def rows(self, table: str, **where) -> list[dict]:
        clause = " and ".join(f"{k} = %s" for k in where)
        return self.db.execute(
            f"select * from {table} where {clause}", list(where.values())
        ).fetchall()

    def row(self, table: str, **where) -> dict:
        found = self.rows(table, **where)
        self.assertEqual(len(found), 1, f"{table} {where}")
        return found[0]

    def workspace(self) -> str:
        account = str(
            self.db.execute("insert into account default values returning id").fetchone()["id"]
        )
        self.addCleanup(self.db.execute, "delete from account where id = %s", [account])
        return account

    def conversation(self, user: str, **deal) -> tuple[str, str]:
        thread = self.insert("thread", user_id=user, contact_name="Dana", channel="intake_form")
        return thread, self.insert("deal", user_id=user, thread_id=thread, **deal)

    def quote(self, user: str, deal: str, **values) -> str:
        return self.insert("quote", user_id=user, deal_id=deal, total=1200.5, **values)

    def invoice(self, user: str, deal: str, **values) -> str:
        values = {"number": "INV-0001", "amount": 1200.5, "due_at": "2026-01-10T00:00:00Z"} | values
        return self.insert("invoice", user_id=user, deal_id=deal, **values)

    def app_setting(self, user: str, **values) -> None:
        cols = ", ".join(["user_id", *values])
        marks = ", ".join(["%s"] * (len(values) + 1))
        self.db.execute(
            f"insert into app_setting ({cols}) values ({marks})", [user, *values.values()]
        )

    def approval(self, user: str, action_type: str, **payload) -> str:
        return self.insert(
            "approval", user_id=user, action_type=action_type, risk="high", payload=payload
        )

    def drain(self) -> list[dict]:
        """Run this workspace's queued jobs, as the worker would."""
        return worker.drain(600, user_id=self.me).ran

    def end_hold(self, card: str) -> dict | None:
        """The hold on this card is over and a worker carries it out. Its letter
        is still to be delivered, which is `drain`. None if there is no hold."""
        self.db.execute(
            "update job set run_after = now() where user_id = %s and kind = 'carry_out' "
            "and status = 'queued' and payload->>'approval_id' = %s", [self.me, card]
        )
        with as_user(self.me), connection() as conn:
            leased = jobs.lease(
                conn, kinds=["carry_out"], worker="test", lease_seconds=30, user_id=self.me
            )
        return worker.run_one(leased[0]) if leased else None

    def say_yes(self, card: str):
        """Approve, and let the hold run out."""
        res = self.post(f"/approvals/{card}/approve")
        if res.status_code == 202:
            self.end_hold(card)
        return res

    # ── requests ────────────────────────────────────────────────────────

    def call(self, method: str, path: str, *, user: str | None = None, **kw):
        headers = tokens.bearer(user or self.me) | kw.pop("headers", {})
        return self.http.request(method, path, headers=headers, **kw)

    def post(self, path: str, **kw):
        return self.call("POST", path, **kw)

    def at_once(self, *calls):
        """Run every callable at the same moment, each on its own thread."""
        barrier = Barrier(len(calls))

        def run(fn):
            barrier.wait()
            return fn()

        with ThreadPoolExecutor(len(calls)) as pool:
            return [f.result() for f in [pool.submit(run, fn) for fn in calls]]
