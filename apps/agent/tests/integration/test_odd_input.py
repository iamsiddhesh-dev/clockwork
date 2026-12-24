"""What nobody's browser sends: ids that are not ids, characters postgres
cannot store, numbers with no end. Each is the caller's mistake, and says so."""

import re

from clockwork.api import app
from tests.integration.base import DatabaseTest

NUL = "a\0b"


class OddInputTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam")
        self.thread, _ = self.conversation(self.me)

    def test_a_malformed_id_is_not_found_on_any_route(self):
        """Every route that has one in its path, whatever else it asks for."""
        tried = 0
        for path, methods in app.openapi()["paths"].items():
            if "{" not in path:
                continue
            for method in methods:
                url = re.sub(r"\{\w+\}", "not-an-id", path)
                res = self.call(method.upper(), url, json={
                    "body": "x", "message_id": self.thread, "payload": {"body": "x"}, "contact_email": None,
                    "contact_name": "x", "message": "x", "paid_at": "2026-01-01T00:00:00Z",
                })
                with self.subTest(method=method, path=path):
                    self.assertEqual(res.status_code, 404, res.text)
                    self.assertIsInstance(res.json()["detail"], str)
                tried += 1
        self.assertGreater(tried, 20)

    def test_a_character_postgres_cannot_store_is_refused(self):
        card = self.approval(self.me, "send_email", thread_id=self.thread, body="Hello")
        asked = {
            "the public form": self.http.post(
                f"/intake/{self.me}", json={"contact_name": NUL, "message": NUL}
            ),
            "a pasted reply": self.post(f"/threads/{self.thread}/messages", json={"body": NUL}),
            "an edited letter": self.call(
                "PATCH", f"/approvals/{card}", json={"payload": {"body": NUL}}
            ),
            "a profile": self.call("PATCH", "/profile", json={"title": NUL}),
            "a list in it": self.call("PATCH", "/profile", json={"links": {"github": NUL}}),
            "a search": self.call("GET", "/search", params={"q": NUL}),
        }
        for what, res in asked.items():
            with self.subTest(what):
                self.assertEqual(res.status_code, 422, res.text)
                self.assertIsInstance(res.json()["detail"], str)

    def test_a_number_no_column_holds_is_refused(self):
        res = self.call("GET", "/opportunities", params={"offset": 10**30})
        self.assertEqual(res.status_code, 422, res.text)

    def test_the_clock_moves_forward_by_days_a_date_can_hold(self):
        for days in ("NaN", "Infinity", "-3", "0", "1e9"):
            with self.subTest(days):
                res = self.post(
                    "/clock/advance", content=f'{{"days": {days}}}',
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(res.status_code, 422, res.text)
        self.assertEqual(self.call("GET", "/today").status_code, 200)
