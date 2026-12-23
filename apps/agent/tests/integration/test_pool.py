"""The pool, and the shape of what comes out of it."""

from threading import Event, Thread
from unittest.mock import patch

from psycopg_pool import ConnectionPool

from clockwork import clock
from clockwork.db import (
    CHECK_AFTER_IDLE_SECONDS,
    as_user,
    close_pool,
    connection,
    get_pool,
    transaction,
)
from clockwork.repo import NotFound, invoices, threads
from tests.integration.base import DatabaseTest


class PoolTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.enterContext(as_user(self.me))  # as a signed-in request runs

    def test_rows_can_go_to_the_browser_as_they_are(self):
        _, deal = self.conversation(self.me)
        invoice = self.invoice(self.me, deal, line_items=[{"amount": 1.5}])
        with transaction() as conn:
            row = invoices.lock(conn, invoice, user_id=self.me)
        self.assertEqual((row["id"], row["user_id"]), (invoice, self.me))
        self.assertEqual(row["amount"], 1200.5)
        self.assertEqual(row["due_at"], "2026-01-10T00:00:00+00:00")
        self.assertEqual(row["line_items"], [{"amount": 1.5}])

    def test_nothing_is_prepared_on_the_server(self):
        """A transaction pooler may run the next statement on a server
        connection that never saw the PREPARE."""
        with connection() as conn:
            for _ in range(20):
                conn.execute("select %s::int", [1])
            count = conn.execute("select count(*) as n from pg_prepared_statements").fetchone()
        self.assertEqual(count["n"], 0)

    def left_idle(self, conn) -> None:
        conn._used_at -= CHECK_AFTER_IDLE_SECONDS

    def test_a_dropped_connection_is_replaced_after_sitting_idle(self):
        with connection() as conn:
            pid = conn.info.backend_pid
        self.left_idle(conn)
        self.db.execute("select pg_terminate_backend(%s)", [pid])
        with connection() as conn:
            self.assertNotEqual(conn.info.backend_pid, pid)

    def test_only_an_idle_or_failed_connection_is_tested(self):
        def tested(after=None) -> bool:
            with connection() as conn:
                pass
            if after:
                after(conn)
            with patch.object(ConnectionPool, "check_connection") as check:
                with connection():
                    pass
            return check.called

        def fail(_):
            with self.assertRaises(ZeroDivisionError):
                with connection():
                    1 / 0

        close_pool()  # so there is one connection, not several taken in turn
        self.assertFalse(tested())
        self.assertTrue(tested(after=self.left_idle))
        self.assertTrue(tested(after=fail))

    def test_an_exception_undoes_the_block(self):
        with self.assertRaises(NotFound):
            with transaction() as conn:
                thread = threads.create(conn, user_id=self.me, channel="email")
                threads.add_message(
                    conn, thread, user_id=self.other, direction="inbound", body="x"
                )
        self.assertEqual(self.rows("thread", user_id=self.me), [])

    def test_the_clock_read_inside_a_transaction_needs_no_second_connection(self):
        """With every other connection taken, approving must still finish."""
        thread, deal = self.conversation(self.me)
        approval = self.approval(
            self.me, "send_invoice", invoice_id=self.invoice(self.me, deal), thread_id=thread,
            body="I",
        )
        release, holders, held = Event(), [], []

        def hold(ready: Event) -> None:
            with as_user(self.me), connection():  # a new thread starts with no scope
                ready.set()
                release.wait(30)

        for _ in range(get_pool().max_size - 1):
            ready = Event()
            holders.append(Thread(target=hold, args=(ready,)))
            holders[-1].start()
            held.append(ready.wait(10))
        try:
            self.assertTrue(all(held))
            self.assertEqual(self.say_yes(approval).status_code, 202)
            self.assertEqual(self.row("approval", id=approval)["status"], "approved")
        finally:
            release.set()
            for t in holders:
                t.join()


class ClockTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.enterContext(as_user(self.me))

    def test_advance_adds_up_and_reset_clears_it(self):
        start = self.call("GET", "/clock").json()["now"]
        for days in (3, 4):
            with transaction() as conn:
                before = clock.now(self.me, conn)
            moved = clock.advance(self.me, days) - before
            self.assertEqual(round(moved.total_seconds() / 86400), days)
        self.assertEqual(self.row("app_setting", user_id=self.me)["clock_offset_seconds"], 7 * 86400)
        clock.reset(self.me)
        elapsed = clock.now(self.me) - clock.datetime.fromisoformat(start)
        self.assertLess(elapsed.total_seconds(), 60)
