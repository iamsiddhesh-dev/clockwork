"""Postgres itself keeps workspaces apart, whatever the SQL says.

These tests send SQL straight to the database as `clockwork_user` with one
workspace's claims, the way the api runs a signed-in request
(docs/adr/0007-row-level-security.md), and leave out the `where user_id`
that every query in repo/ carries. Another workspace's rows must still be
out of reach. The catalog test makes a new table fail here until it has a
policy, the way test_tenancy.py does for a new route.
"""

import json
from unittest.mock import patch

import psycopg

from clockwork import db
from clockwork.repo import profiles, threads
from tests.integration.base import DatabaseTest

ROLE = "clockwork_user"
# Tables the api never touches as a workspace. The free model allowance is
# shared by all of them (clockwork/llm/capacity.py).
NOT_A_WORKSPACE_TABLE = {"schema_migrations", "llm_budget", "llm_bucket", "ops_tally"}
WRITE = {"SELECT", "INSERT", "UPDATE", "DELETE"}


class RowSecurityTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        for user in (self.me, self.other):
            _, deal = self.conversation(user, intent="Row security")
            self.invoice(user, deal, quote_id=self.quote(user, deal))
            self.approval(user, "send_reply", body="hi")
            self.app_setting(user, clock_offset_seconds=0)

    def tables(self) -> list[str]:
        rows = self.db.execute(
            "select tablename from pg_tables where schemaname = 'public' order by 1"
        ).fetchall()
        return [r["tablename"] for r in rows]

    def owner_column(self, table: str) -> str:
        return "id" if table == "account" else "user_id"

    def as_workspace(self, user: str | None):
        """A transaction on the test connection, as the api runs a request,
        rolled back at the end whatever happened inside."""
        tx = self.db.transaction(force_rollback=True)
        tx.__enter__()
        self.addCleanup(tx.__exit__, None, None, None)
        self.db.execute("select set_config('role', %s, true)", [ROLE])
        if user:
            claims = json.dumps({"sub": user, "role": "authenticated"})
            self.db.execute("select set_config('request.jwt.claims', %s, true)", [claims])
        return self.db

    # ── the catalog ─────────────────────────────────────────────────────

    def test_every_table_has_row_security_and_a_policy(self):
        policies = self.db.execute(
            "select tablename, roles::text[] as roles, qual, with_check "
            "from pg_policies where schemaname = 'public'"
        ).fetchall()
        flags = {
            r["relname"]: r["relrowsecurity"]
            for r in self.db.execute(
                "select c.relname, c.relrowsecurity from pg_class c "
                "join pg_namespace n on n.oid = c.relnamespace "
                "where n.nspname = 'public' and c.relkind = 'r'"
            ).fetchall()
        }
        for table in self.tables():
            with self.subTest(table=table):
                self.assertTrue(flags[table], "row level security is off")
                mine = [p for p in policies if p["tablename"] == table]
                if table in NOT_A_WORKSPACE_TABLE:
                    self.assertEqual(mine, [])
                    continue
                self.assertEqual(len(mine), 1, mine)
                column = self.owner_column(table)
                self.assertEqual(mine[0]["roles"], [ROLE])
                for clause in (mine[0]["qual"], mine[0]["with_check"]):
                    self.assertIn(f"{column} = ( SELECT auth.uid()", clause)

    def test_only_the_api_role_can_touch_the_tables(self):
        grants = self.db.execute(
            "select table_name, grantee, privilege_type from information_schema.role_table_grants "
            "where table_schema = 'public' and grantee in ('anon', 'authenticated', %s)",
            [ROLE],
        ).fetchall()
        for table in self.tables():
            with self.subTest(table=table):
                held = {(g["grantee"], g["privilege_type"]) for g in grants if g["table_name"] == table}
                expected = set() if table in NOT_A_WORKSPACE_TABLE else {(ROLE, p) for p in WRITE}
                self.assertEqual(held, expected)

    # ── sql with no where ───────────────────────────────────────────────

    def test_a_read_with_no_where_sees_only_its_own_workspace(self):
        conn = self.as_workspace(self.me)
        for table in self.tables():
            if table in NOT_A_WORKSPACE_TABLE:
                continue
            with self.subTest(table=table):
                owners = {
                    str(r["owner"])
                    for r in conn.execute(
                        f"select {self.owner_column(table)} as owner from {table}"
                    ).fetchall()
                }
                self.assertLessEqual(owners, {self.me})
                if table in ("account", "thread", "deal", "quote", "invoice", "approval", "app_setting"):
                    self.assertEqual(owners, {self.me})

    def test_asking_for_another_workspace_by_id_finds_nothing(self):
        conn = self.as_workspace(self.me)
        found = conn.execute(
            "select count(*) as n from thread where user_id = %s", [self.other]
        ).fetchone()
        self.assertEqual(found["n"], 0)

    def test_updates_and_deletes_with_no_where_leave_others_alone(self):
        conn = self.as_workspace(self.me)
        conn.execute("update thread set contact_name = 'Changed'")
        conn.execute("delete from approval")
        self.assertEqual(self.rows_now(conn, "thread", "contact_name"), {"Changed"})
        self.assertEqual(self.rows_now(conn, "approval", "id"), set())
        # Back as the owner of the tables, inside the same transaction.
        conn.execute("reset role")
        theirs = conn.execute(
            "select contact_name from thread where user_id = %s", [self.other]
        ).fetchall()
        self.assertEqual({r["contact_name"] for r in theirs}, {"Dana"})
        left = conn.execute(
            "select count(*) as n from approval where user_id = %s", [self.other]
        ).fetchone()
        self.assertEqual(left["n"], 1)

    def rows_now(self, conn, table: str, column: str) -> set:
        return {r[column] for r in conn.execute(f"select {column} from {table}").fetchall()}

    def test_a_row_cannot_be_written_into_another_workspace(self):
        conn = self.as_workspace(self.me)
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            with conn.transaction():
                conn.execute(
                    "insert into thread (user_id, contact_name, channel) values (%s, 'X', 'intake_form')",
                    [self.other],
                )
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            with conn.transaction():
                conn.execute("update thread set user_id = %s", [self.other])

    def test_no_claims_means_no_rows(self):
        conn = self.as_workspace(None)
        for table in ("account", "thread", "approval"):
            with self.subTest(table=table):
                self.assertEqual(conn.execute(f"select * from {table}").fetchall(), [])

    def test_the_data_api_roles_are_refused_outright(self):
        for role in ("anon", "authenticated"):
            with self.subTest(role=role):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    with self.db.transaction():
                        self.db.execute("select set_config('role', %s, true)", [role])
                        self.db.execute("select * from thread")

    # ── the app's own connections ───────────────────────────────────────

    def test_the_app_runs_a_workspace_as_that_workspace(self):
        with db.as_user(self.me), db.connection() as conn:
            role = conn.execute("select current_user as r").fetchone()["r"]
            owners = {r["user_id"] for r in conn.execute("select user_id from thread").fetchall()}
            # repo functions still work, and still name the workspace
            listed = threads.latest_first(conn, user_id=self.me, limit=50, offset=0)[0]
        self.assertEqual(role, ROLE)
        self.assertEqual(owners, {self.me})
        self.assertTrue(listed)

    def test_the_settings_end_with_the_block(self):
        with db.as_user(self.me), db.connection() as conn:
            pass
        # Back in the pool now and idle; nothing else in this test uses it.
        row = conn.execute(
            "select current_user as r, current_setting('request.jwt.claims', true) as c"
        ).fetchone()
        self.assertNotEqual(row["r"], ROLE)
        self.assertIn(row["c"], (None, ""))

    def who(self, conn) -> dict:
        return conn.execute("select current_user as role, auth.uid() as uid").fetchone()

    def test_a_signed_in_request_runs_as_its_workspace(self):
        seen, real = [], profiles.get

        def spy(conn, *, user_id):
            seen.append(self.who(conn))
            return real(conn, user_id=user_id)

        with patch.object(profiles, "get", spy):
            for user in (self.me, self.other, self.me):
                self.assertEqual(self.call("GET", "/profile", user=user).status_code, 200)
        self.assertEqual(
            seen, [{"role": ROLE, "uid": u} for u in (self.me, self.other, self.me)]
        )

    def test_the_intake_form_runs_as_the_workspace_it_names(self):
        self.insert("profile", user_id=self.other, name="Sam")
        seen, real = [], profiles.public_card

        def spy(conn, *, user_id):
            seen.append(self.who(conn))
            return real(conn, user_id=user_id)

        with patch.object(profiles, "public_card", spy):
            response = self.http.get(f"/intake/{self.other}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(seen, [{"role": ROLE, "uid": self.other}])

    def test_one_statement_alone_runs_as_the_workspace(self):
        rows = db.run_alone(
            self.me, psycopg.sql.SQL("select current_user as role, auth.uid() as uid")
        )
        self.assertEqual(rows, [{"role": ROLE, "uid": self.me}])
        # and leaves nothing behind on the connection
        with db.as_service(), db.connection() as conn:
            self.assertNotEqual(conn.execute("select current_user as r").fetchone()["r"], ROLE)

    def test_a_failed_statement_alone_is_rolled_back(self):
        with self.assertRaises(psycopg.errors.DivisionByZero):
            db.run_alone(self.me, psycopg.sql.SQL("select 1 / 0"))
        self.assertEqual(db.run_alone(self.me, psycopg.sql.SQL("select 1 as one")), [{"one": 1}])

    def test_no_scope_is_refused(self):
        with self.assertRaises(db.NoScope):
            with db.connection():
                pass
