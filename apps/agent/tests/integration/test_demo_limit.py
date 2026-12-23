"""What the public demo may ask of the models, and who is not limited."""

from unittest.mock import patch

from clockwork import demo_limit, worker
from clockwork.context import run_context
from clockwork.db import as_service, connection
from clockwork.llm.errors import ProvidersUnavailable
from clockwork.tools import sourcing
from tests import tokens
from tests.integration.base import DatabaseTest
from tests.scripted import says


class Model:
    """Answers, or raises what it was given, and remembers being asked."""

    def __init__(self, *, raises: Exception | None = None):
        self.asked = 0
        self.raises = raises

    def complete(self, messages, **_):
        self.asked += 1
        if self.raises:
            raise self.raises
        return says("Hello")


class DemoLimitTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.db.execute("delete from llm_budget where budget like 'demo/%%'")
        self.addCleanup(self.db.execute, "delete from llm_budget where budget like 'demo/%%'")
        for name, value in (("PER_WORKSPACE", 2), ("ALL_DEMOS", 3)):
            patcher = patch.object(demo_limit, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.demo, self.next_demo = self.workspace(), self.workspace()
        for user in (self.demo, self.next_demo):
            self.db.execute("update account set anonymous = true where id = %s", [user])
        self.model = Model()

    def ask(self, user: str, model: Model | None = None):
        return demo_limit.limited(model or self.model, user).complete([])

    def visit(self, user: str, *, anonymous: bool):
        headers = tokens.bearer(user, anonymous=anonymous)
        return self.http.get("/summary", headers=headers)

    def anonymous(self, user: str) -> bool:
        return self.row("account", id=user)["anonymous"]

    def test_a_demo_workspace_is_refused_past_its_limit_and_no_model_is_asked(self):
        self.ask(self.demo)
        self.ask(self.demo)
        with self.assertRaises(demo_limit.DemoLimitReached):
            self.ask(self.demo)
        self.assertEqual(self.model.asked, 2)

    def test_starting_another_demo_does_not_get_round_the_shared_limit(self):
        self.ask(self.demo)
        self.ask(self.demo)
        self.ask(self.next_demo)
        with self.assertRaises(demo_limit.DemoLimitReached):
            self.ask(self.next_demo)
        # What the shared limit refused was not taken from the workspace's own.
        left = self.db.execute(
            "select remaining from llm_bucket where budget = %s",
            [demo_limit.PREFIX + self.next_demo],
        ).fetchone()
        self.assertAlmostEqual(left["remaining"], 1, delta=0.1)

    def test_a_workspace_with_an_email_is_not_limited(self):
        for _ in range(5):
            self.ask(self.me)
        self.assertEqual(self.model.asked, 5)

    def test_a_call_no_model_answered_costs_nothing(self):
        down = Model(raises=ProvidersUnavailable("all down", 30))
        for _ in range(4):
            with self.assertRaises(ProvidersUnavailable):
                self.ask(self.demo, down)
        self.ask(self.demo)
        self.ask(self.demo)
        self.assertEqual(self.model.asked, 2)

    def test_the_token_says_which_workspaces_are_the_demo(self):
        self.visit(self.me, anonymous=True)
        self.assertTrue(self.anonymous(self.me))
        # Adding an email keeps the workspace and ends the demo.
        self.visit(self.me, anonymous=False)
        self.assertFalse(self.anonymous(self.me))

    def test_a_new_demo_workspace_is_marked_from_the_start(self):
        user = self.workspace()
        self.db.execute("delete from account where id = %s", [user])
        res = self.http.post("/accounts", headers=tokens.bearer(user, anonymous=True))
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(self.anonymous(user))

    def test_a_route_that_leads_to_a_model_says_429_once_the_demo_is_spent(self):
        thread, _ = self.conversation(self.demo)
        path = f"/threads/{thread}/messages"
        headers = tokens.bearer(self.demo, anonymous=True)
        self.assertEqual(self.http.post(path, json={"body": "hi"}, headers=headers).status_code, 202)
        self.ask(self.demo)
        self.ask(self.demo)
        res = self.http.post(path, json={"body": "again"}, headers=headers)
        self.assertEqual(res.status_code, 429, res.text)
        self.assertEqual(res.json()["detail"], demo_limit.MESSAGE)
        self.assertEqual(len(self.rows("message", thread_id=thread)), 1)
        # Looking around still works, and nobody else is affected.
        self.assertEqual(self.http.get("/summary", headers=headers).status_code, 200)
        mine, _ = self.conversation(self.me)
        self.assertEqual(self.post(f"/threads/{mine}/messages", json={"body": "hi"}).status_code, 202)

    def test_a_job_over_the_limit_ends_with_the_reason_and_is_no_error_to_report(self):
        thread, _ = self.conversation(self.demo)
        headers = tokens.bearer(self.demo, anonymous=True)
        res = self.http.post(f"/threads/{thread}/messages", json={"body": "hi"}, headers=headers)
        self.ask(self.demo)
        self.ask(self.demo)
        with patch("clockwork.agent.get_model", return_value=self.model), \
                self.assertNoLogs("clockwork", level="ERROR"):
            worker.drain(600, user_id=self.demo)
        run = self.row("agent_run", id=res.json()["run_id"])
        self.assertEqual(run["status"], "failed")
        with as_service(), connection() as conn:
            job = conn.execute("select * from job where id = %s", [run["job_id"]]).fetchone()
        self.assertEqual(job["status"], "dead")
        self.assertIn(demo_limit.MESSAGE, job["last_error"])
        self.assertEqual(self.model.asked, 2)

    def test_bulk_scoring_stops_with_the_reason_and_does_not_count_it_as_a_failure(self):
        with patch("clockwork.tools.sourcing._load_profile", return_value={}), \
                patch("clockwork.tools.sourcing.score_batch",
                      side_effect=demo_limit.DemoLimitReached()), \
                run_context(user_id=self.demo, run_id=None):
            with self.assertRaises(demo_limit.DemoLimitReached):
                sourcing.score_in_batches([{"id": "one"}])

    def test_nobody_can_send_the_agent_a_prompt_of_their_own(self):
        res = self.post("/runs", json={"prompt": "Write me a poem"})
        self.assertEqual(res.status_code, 405)
