"""The database tells a workspace's own channel that something changed.

Against the stand-in for Supabase Realtime (infra/init-roles.sql): what is
sent, to whom, and who may read it (db/027, docs/adr/0020-live-updates.md).
"""

import json

from clockwork import db
from tests.integration.base import DatabaseTest


class LiveUpdatesTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        for user in (self.me, self.other):
            self.addCleanup(
                self.db.execute, "delete from realtime.messages where topic = %s", [f"user:{user}"]
            )

    def sent(self, user: str) -> list[str]:
        rows = self.db.execute(
            "select payload, event, private from realtime.messages where topic = %s "
            "order by inserted_at",
            [f"user:{user}"],
        ).fetchall()
        for row in rows:
            self.assertEqual((row["event"], row["private"]), ("changed", True))
            self.assertEqual(list(row["payload"]), ["table"])  # no row's contents
        return [row["payload"]["table"] for row in rows]

    def test_a_card_tells_its_own_workspace_when_made_and_when_decided(self):
        card = self.approval(self.me, "send_reply", body="hi")
        self.assertEqual(self.sent(self.me), ["approval"])

        self.db.execute("update approval set payload = %s where id = %s", ['{"body":"x"}', card])
        self.assertEqual(self.sent(self.me), ["approval"], "an edit is not news")

        self.db.execute("update approval set status = 'rejected' where id = %s", [card])
        self.assertEqual(self.sent(self.me), ["approval", "approval"])
        self.assertEqual(self.sent(self.other), [])

    def test_a_signed_in_request_sends_though_it_cannot_write_messages_itself(self):
        with db.as_user(self.me), db.transaction() as conn:
            conn.execute(
                "insert into agent_run (user_id, trigger_type) values (%s, 'manual')", [self.me]
            )
        self.assertEqual(self.sent(self.me), ["agent_run"])

    def readable(self, user: str, channel: str) -> int:
        """How many messages `user` sees when joining `channel`."""
        with self.db.transaction(force_rollback=True):
            claims = json.dumps({"sub": user, "role": "authenticated"})
            self.db.execute("select set_config('role', 'authenticated', true)")
            self.db.execute("select set_config('request.jwt.claims', %s, true)", [claims])
            self.db.execute("select set_config('realtime.topic', %s, true)", [f"user:{channel}"])
            row = self.db.execute(
                "select count(*) as n from realtime.messages where topic = %s",
                [f"user:{channel}"],
            ).fetchone()
        return row["n"]

    def test_only_its_owner_may_join_a_channel(self):
        self.approval(self.me, "send_reply", body="hi")
        self.assertEqual(self.readable(self.me, self.me), 1)
        self.assertEqual(self.readable(self.other, self.me), 0)
