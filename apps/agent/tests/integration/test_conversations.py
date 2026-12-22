"""A message arriving, and the drafts and check-ins it leads to."""

from unittest.mock import patch

from clockwork.context import run_context
from clockwork.repo import NotFound
from clockwork.tools.batch_a import draft_reply, log_message
from clockwork.tools.pitching import draft_pitch_for
from clockwork.tools.scheduling import schedule_task
from tests.integration.base import DatabaseTest

BROKEN = RuntimeError("the database went away")


class InboundTest(DatabaseTest):
    def queued(self, run_id: str) -> dict:
        run = self.row("agent_run", id=run_id)
        self.assertEqual((run["status"], run["trigger_type"]), ("running", "message"))
        job = self.row("job", id=run["job_id"])
        self.assertEqual((job["kind"], job["payload"]["run_id"]), ("run_agent", run_id))
        return job

    def test_intake_saves_the_enquiry_and_answers_before_the_agent_runs(self):
        with patch("clockwork.agent.get_model", side_effect=BROKEN):
            res = self.http.post(
                f"/intake/{self.me}", json={"contact_name": "Dana", "message": "Need an app"}
            )
        body = res.json()
        self.assertEqual(res.status_code, 202, res.text)
        self.assertEqual(self.row("message", thread_id=body["thread_id"])["body"], "Need an app")
        self.assertEqual(str(self.row("deal", user_id=self.me)["id"]), body["deal_id"])
        job = self.queued(body["run_id"])
        self.assertIn(body["thread_id"], job["payload"]["prompt"])

    def test_a_client_reply_is_logged_on_the_thread(self):
        thread, _ = self.conversation(self.me)
        res = self.post(f"/threads/{thread}/messages", json={"body": " Sounds good "})
        self.assertEqual(res.status_code, 202, res.text)
        message = self.row("message", thread_id=thread)
        self.assertEqual((message["direction"], message["body"]), ("inbound", "Sounds good"))
        self.assertIsNotNone(self.row("thread", id=thread)["last_message_at"])
        self.queued(res.json()["run_id"])

    def test_a_reply_sent_twice_with_one_key_is_one_message_and_one_job(self):
        thread, _ = self.conversation(self.me)
        key = {"Idempotency-Key": "reply-1"}
        path = f"/threads/{thread}/messages"
        first = self.post(path, json={"body": "hi"}, headers=key)
        again = self.post(path, json={"body": "hi"}, headers=key)
        self.assertEqual(first.json(), again.json())
        self.assertEqual(again.status_code, 202)
        self.assertEqual(len(self.rows("message", thread_id=thread)), 1)
        self.assertEqual(len(self.rows("job", user_id=self.me)), 1)

    def test_a_reply_cannot_be_logged_on_another_workspaces_thread(self):
        thread, _ = self.conversation(self.other)
        res = self.post(f"/threads/{thread}/messages", json={"body": "hi"})
        self.assertEqual(res.status_code, 404)
        self.assertEqual(self.rows("message", thread_id=thread), [])
        self.assertEqual(self.rows("job", user_id=self.me), [])


class ToolTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam")
        self.enterContext(run_context(user_id=self.me, run_id=None))

    def test_a_reply_queues_a_card_and_a_follow_up_together(self):
        thread, _ = self.conversation(self.me)
        with patch("clockwork.tools.batch_a.invoke_model", return_value="Thanks"):
            with patch("clockwork.tools.batch_a.write_task", side_effect=BROKEN):
                with self.assertRaises(RuntimeError):
                    draft_reply(thread)
            self.assertEqual(self.rows("approval", user_id=self.me), [])
            draft_reply(thread)
        self.assertEqual(self.row("approval", user_id=self.me)["payload"]["thread_id"], thread)
        self.assertEqual(self.row("task", user_id=self.me)["kind"], "follow_up")

    def test_a_pitch_queues_a_card_marks_the_lead_and_arms_a_follow_up_together(self):
        opp = self.insert(
            "opportunity", user_id=self.me, external_id="x1", title="Build it", fit_evidence={}
        )
        with patch("clockwork.tools.pitching.invoke_model", return_value="Hi"):
            with patch("clockwork.tools.pitching.write_task", side_effect=BROKEN):
                with self.assertRaises(RuntimeError):
                    draft_pitch_for(opp)
            self.assertEqual(self.rows("approval", user_id=self.me), [])
            self.assertEqual(self.row("opportunity", id=opp)["status"], "new")
            draft_pitch_for(opp)
        self.assertEqual(self.row("opportunity", id=opp)["status"], "pitched")
        self.assertEqual(len(self.rows("approval", user_id=self.me)), 1)
        self.assertEqual(len(self.rows("task", user_id=self.me)), 1)

    def test_log_message_refuses_another_workspaces_thread(self):
        thread, _ = self.conversation(self.other)
        with self.assertRaises(NotFound):
            log_message(thread, "outbound", "hello")
        self.assertEqual(self.rows("message", thread_id=thread), [])

    def test_scheduling_again_moves_the_same_task(self):
        thread, _ = self.conversation(self.me)
        first = schedule_task("follow_up", "thread", thread, 3, "a")
        second = schedule_task("follow_up", "thread", thread, 5, "b")
        self.assertEqual(first, second)
        self.assertEqual(self.row("task", user_id=self.me)["payload"], {"reason": "b"})

    def test_scheduling_cannot_take_over_another_workspaces_task(self):
        thread, _ = self.conversation(self.other)
        task = self.insert(
            "task", user_id=self.other, kind="follow_up", subject_type="thread",
            subject_id=thread, due_at="2099-01-01T00:00:00Z",
            idempotency_key=f"follow_up:thread:{thread}",
        )
        before = self.row("task", id=task)
        schedule_task("follow_up", "thread", thread, 1, "mine")
        self.assertEqual(self.row("task", id=task), before)
        # Same key, but this workspace's own row: the two never meet.
        mine = self.row("task", user_id=self.me)
        self.assertNotEqual(str(mine["id"]), task)
