"""The pool, and the shape of what comes out of it."""

from threading import Event, Thread

from clockwork import clock
from clockwork.db import connection, get_client, get_pool, transaction
from clockwork.repo import NotFound, invoices, opportunities, threads
from tests.integration.base import DatabaseTest


class PoolTest(DatabaseTest):
    def test_rows_match_the_rest_client(self):
        """Both paths are in use at once, so a row must not change type
        depending on which one read it."""
        _, deal = self.conversation(self.me)
        invoice = self.invoice(self.me, deal, line_items=[{"amount": 1.5}])
        opp = self.insert("opportunity", user_id=self.me, external_id="x1", raw={"a": [1, None]})

        for table, row_id, read in (
            ("invoice", invoice, invoices.lock),
            ("opportunity", opp, opportunities.lock),
        ):
            over_rest = get_client().table(table).select("*").eq("id", row_id).execute().data[0]
            with transaction() as conn:
                direct = read(conn, row_id, user_id=self.me)
            self.assertEqual(direct.keys(), over_rest.keys())
            for column, value in direct.items():
                if column.endswith("_at") and value is not None:
                    value, expected = (clock.datetime.fromisoformat(v) for v in (value, over_rest[column]))
                    self.assertEqual(value, expected, column)
                else:
                    self.assertEqual(value, over_rest[column], column)

    def test_nothing_is_prepared_on_the_server(self):
        """A transaction pooler may run the next statement on a server
        connection that never saw the PREPARE."""
        with connection() as conn:
            for _ in range(20):
                conn.execute("select %s::int", [1])
            count = conn.execute("select count(*) as n from pg_prepared_statements").fetchone()
        self.assertEqual(count["n"], 0)

    def test_a_dropped_connection_is_replaced(self):
        with connection() as conn:
            pid = conn.info.backend_pid
        self.db.execute("select pg_terminate_backend(%s)", [pid])
        with connection() as conn:
            self.assertNotEqual(conn.info.backend_pid, pid)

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
            with connection():
                ready.set()
                release.wait(30)

        for _ in range(get_pool().max_size - 1):
            ready = Event()
            holders.append(Thread(target=hold, args=(ready,)))
            holders[-1].start()
            held.append(ready.wait(10))
        try:
            self.assertTrue(all(held))
            self.assertEqual(self.post(f"/approvals/{approval}/approve").status_code, 200)
        finally:
            release.set()
            for t in holders:
                t.join()


class ClockTest(DatabaseTest):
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
