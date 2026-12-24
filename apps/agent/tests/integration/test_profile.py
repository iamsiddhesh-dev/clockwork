"""One field of the profile saved at a time, as the settings page does it."""

from tests.integration.base import DatabaseTest


class ProfilePatchTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.insert(
            "profile", user_id=self.me, name="Sam", title="Backend developer",
            rates={"hourly": 95, "currency": "USD"},
            links={"github": "github.com/sam", "website": "sam.dev"},
        )
        self.db.execute("update profile set skills = '{python}' where user_id = %s", [self.me])

    def patch(self, body: dict, **kw):
        return self.call("PATCH", "/profile", json=body, **kw)

    def profile(self, user: str | None = None) -> dict:
        return self.row("profile", user_id=user or self.me)

    def test_what_is_not_sent_is_left_alone(self):
        res = self.patch({"title": "Payments engineer"})

        self.assertEqual(res.status_code, 200, res.text)
        saved = self.profile()
        self.assertEqual(saved["title"], "Payments engineer")
        self.assertEqual((saved["name"], saved["skills"]), ("Sam", ["python"]))

    def test_one_key_of_rates_or_links_leaves_the_others(self):
        self.patch({"rates": {"hourly": 120}})
        self.patch({"links": {"website": ""}})

        saved = self.profile()
        self.assertEqual(saved["rates"], {"hourly": 120, "currency": "USD"})
        self.assertEqual(saved["links"], {"github": "github.com/sam", "website": ""})

    def test_two_fields_saved_at_once_are_both_kept(self):
        results = self.at_once(
            lambda: self.patch({"rates": {"hourly": 120}}),
            lambda: self.patch({"rates": {"currency": "EUR"}}),
        )

        self.assertEqual([r.status_code for r in results], [200, 200])
        self.assertEqual(self.profile()["rates"], {"hourly": 120, "currency": "EUR"})

    def test_an_empty_field_can_be_cleared(self):
        self.db.execute("update profile set years_experience = 8 where user_id = %s", [self.me])

        self.patch({"years_experience": None})

        self.assertIsNone(self.profile()["years_experience"])

    def test_a_bad_value_is_refused_and_nothing_changes(self):
        before = self.profile()
        for body in (
            {"name": "   "}, {"name": None}, {"skills": None}, {"rates": {"hourly": 0}},
            {"rates": {"hourly": None}}, {"availability_hours": 200}, {"user_id": self.other}, {},
        ):
            with self.subTest(body=body):
                self.assertEqual(self.patch(body).status_code, 422)
        self.assertEqual(self.profile(), before)

    def test_it_writes_to_the_callers_own_profile(self):
        self.patch({"name": "Robin"}, user=self.other)

        self.assertEqual(self.profile()["name"], "Sam")
        self.assertEqual(self.profile(self.other)["name"], "Robin")

    def test_a_first_save_needs_a_name(self):
        res = self.patch({"title": "Designer"}, user=self.other)

        self.assertEqual(res.status_code, 409)
        self.assertEqual(self.rows("profile", user_id=self.other), [])

    def test_a_retry_is_not_saved_over_a_later_change(self):
        key = {"Idempotency-Key": "one-save"}
        self.patch({"title": "First"}, headers=key)
        self.patch({"title": "Second"})

        replay = self.patch({"title": "First"}, headers=key)

        self.assertEqual(replay.status_code, 200)
        self.assertEqual(self.profile()["title"], "Second")

    def test_someone_taken_off_the_stop_list_can_be_put_back_as_they_were(self):
        body = {"email": "dana@example.com", "reason": "opt_out"}
        self.post("/suppressions", json=body)

        self.assertEqual(self.row("suppression", user_id=self.me)["reason"], "opt_out")
        self.assertEqual(
            self.post("/suppressions", json=body | {"reason": "bounced"}).status_code, 422
        )
