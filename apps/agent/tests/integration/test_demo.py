"""The demo button: an anonymous sign-in, then `POST /demo`."""

import uuid
from unittest.mock import patch

import psycopg

from clockwork import worker
from tests import tokens
from tests.integration.base import DatabaseTest


class DemoSetup(DatabaseTest):
    def visitor(self) -> str:
        user = str(uuid.uuid4())
        self.addCleanup(self.db.execute, "delete from account where id = %s", [user])
        return user

    def demo(self, user: str, *, anonymous: bool = True):
        return self.http.post("/demo", headers=tokens.bearer(user, anonymous=anonymous))


class DemoTest(DemoSetup):
    def test_fills_a_new_anonymous_workspace_once(self):
        user = self.visitor()
        res = self.demo(user)
        self.assertEqual(res.json(), {"account_id": user, "seeded": True}, res.text)
        counts = {t: len(self.rows(t, user_id=user)) for t in
                  ("profile", "thread", "message", "deal", "quote", "invoice", "opportunity")}
        self.assertEqual(counts["profile"], 1)
        self.assertTrue(all(counts.values()), counts)
        self.assertEqual(self.rows("approval", user_id=user), [])  # no faked audit trail

        self.assertEqual(self.demo(user).json()["seeded"], False)
        self.assertEqual(len(self.rows("thread", user_id=user)), counts["thread"])

    def test_two_clicks_at_once_seed_once(self):
        user = self.visitor()
        results = self.at_once(lambda: self.demo(user), lambda: self.demo(user))
        self.assertEqual(sorted(r.json()["seeded"] for r in results), [False, True])
        self.assertEqual(len(self.rows("profile", user_id=user)), 1)

    def test_a_real_sign_in_never_gets_demo_rows(self):
        user = self.visitor()
        self.assertEqual(self.demo(user, anonymous=False).status_code, 403)
        self.assertEqual(self.rows("account", id=user), [])

    def test_a_workspace_already_set_up_is_left_alone(self):
        self.insert("profile", user_id=self.me, name="Dana")
        res = self.http.post("/demo", headers=tokens.bearer(self.me, anonymous=True))
        self.assertEqual(res.json()["seeded"], False)
        self.assertEqual(self.rows("thread", user_id=self.me), [])


class IdleDemoTest(DemoSetup):
    """A demo nobody has opened for long enough is deleted, and nothing else is."""

    def seeded(self, *, anonymous: bool = True, days_ago: int = 31) -> str:
        user = self.visitor()
        self.demo(user)
        self.db.execute(
            "insert into auth.users (id) values (%s) on conflict do nothing", [user]
        )
        self.addCleanup(self.db.execute, "delete from auth.users where id = %s", [user])
        self.db.execute(
            "update account set anonymous = %s, last_seen_at = now() - make_interval(days => %s) "
            "where id = %s", [anonymous, days_ago, user]
        )
        return user

    def forget(self) -> None:
        worker._upkeep()

    def there(self, user: str) -> bool:
        return bool(self.rows("account", id=user))

    def test_it_goes_with_everything_in_it_and_its_sign_in(self):
        user = self.seeded()
        [thread, *_] = self.rows("thread", user_id=user)
        self.approval(user, "send_email", thread_id=str(thread["id"]), body="Hi")
        self.insert("job", user_id=user, kind="run_agent")
        self.forget()
        self.assertFalse(self.there(user))
        for table in ("profile", "thread", "message", "invoice", "approval", "job"):
            self.assertEqual(self.rows(table, user_id=user), [], table)
        self.assertEqual(self.db.execute(
            "select count(*) as n from auth.users where id = %s", [user]
        ).fetchone()["n"], 0)

    def test_one_opened_lately_stays(self):
        user = self.seeded(days_ago=29)
        self.forget()
        self.assertTrue(self.there(user))

    def test_a_workspace_signed_in_by_email_stays_however_long(self):
        user = self.seeded(anonymous=False, days_ago=400)
        self.forget()
        self.assertTrue(self.there(user))

    def test_a_sign_in_that_has_an_email_is_somebodys(self):
        """Added, and not opened since, so the workspace still says demo."""
        added = not self.db.execute(
            "select 1 from information_schema.columns where table_schema = 'auth' "
            "and table_name = 'users' and column_name = 'email'"
        ).fetchone()
        if added:  # the local stand-in for supabase's table has no such column
            self.db.execute("alter table auth.users add column email text")
            self.addCleanup(self.db.execute, "alter table auth.users drop column email")
        user = self.seeded()
        self.db.execute("update auth.users set email = 'a@b.example' where id = %s", [user])
        self.forget()
        self.assertTrue(self.there(user))

    def test_a_delete_that_fails_does_not_stop_the_queue(self):
        with patch(
            "clockwork.repo.accounts.forget_idle_demos", side_effect=psycopg.Error("no")
        ), self.assertLogs("clockwork.worker", "ERROR"):
            self.forget()
