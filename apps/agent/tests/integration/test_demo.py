"""The demo button: an anonymous sign-in, then `POST /demo`."""

import uuid

from tests import tokens
from tests.integration.base import DatabaseTest


class DemoTest(DatabaseTest):
    def visitor(self) -> str:
        user = str(uuid.uuid4())
        self.addCleanup(self.db.execute, "delete from account where id = %s", [user])
        return user

    def demo(self, user: str, *, anonymous: bool = True):
        return self.http.post("/demo", headers=tokens.bearer(user, anonymous=anonymous))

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
