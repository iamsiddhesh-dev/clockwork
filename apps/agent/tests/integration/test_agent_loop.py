"""An agent run carried through workers that die.

`Killed` stands for the process dying: nothing catches it, so the job stays
leased and the run stays open, as they would. test_chaos.py kills a real one.
"""

import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from psycopg import OperationalError

from clockwork import loop, worker
from clockwork.agent import resume_run
from clockwork.llm.errors import ProvidersUnavailable
from clockwork.schemas import BatchFitScores, LeadScore, PostingScore
from clockwork.steps import LostRun, Steps, save_result
from clockwork.tools import ALL_TOOLS
from clockwork.tools.tool import Tool
from tests.integration.test_async_routes import QUOTER, REPLIER, SCORER, WRITER, AsyncTest
from tests.integration.test_money_writes import quote_draft
from tests.integration.test_reads import ago
from tests.scripted import agent_model, asks_for, call, says

READ_ONLY = {"recall", "get_thread", "extract_requirements"}
PASSING = OperationalError("the connection was lost")


class Killed(BaseException):
    pass


class LoopTest(AsyncTest):
    def setUp(self):
        super().setUp()
        self.insert("profile", user_id=self.me, name="Sam")
        self.thread, self.deal = self.conversation(self.me)

    def say(self) -> str:
        """A run with every tool, so each can be driven through the loop. A
        real client message gets a few of them (test_inbox.py)."""
        run = self.queue(f"/threads/{self.thread}/messages", {"body": "Can you start?"})
        self.db.execute("update agent_run set limited_to_thread = null where id = %s", [run])
        return run

    def transcript(self, run: str) -> list[dict]:
        return [r["message"] for r in self.db.execute(
            "select message from agent_step where run_id = %s order by step", [run]
        ).fetchall()]

    def lease_runs_out(self) -> None:
        self.db.execute(
            "update job set lease_until = now() - interval '1 second' where user_id = %s "
            "and status = 'leased'", [self.me],
        )

    def another_worker_takes_it(self) -> None:
        self.lease_runs_out()
        with worker.as_user(self.me), worker.transaction() as conn:
            worker._reap(conn)
        self.assertIsNotNone(worker._lease_next(list(worker.KINDS), "next", self.me, None))
        # As the next attempt has it, once it has begun.
        self.db.execute(
            "update agent_run set status = 'running', completed_at = null, error = null "
            "where user_id = %s", [self.me])

    def dies(self) -> None:
        with self.assertRaises(Killed):
            self.drain()
        self.lease_runs_out()

    def left(self) -> dict[str, int]:
        return {
            t: len(self.rows(t, user_id=self.me))
            for t in ("message", "approval", "task", "quote", "invoice")
        }

    def conversation_script(self) -> tuple:
        return (
            asks_for(call("get_thread", {"thread_id": self.thread})),
            asks_for(
                call("log_message", {
                    "thread_id": self.thread, "direction": "outbound", "body": "Noted"}),
                call("draft_reply", {"thread_id": self.thread}),
            ),
            asks_for(call("schedule_task", {
                "kind": "check_in", "subject_type": "deal", "subject_id": self.deal,
                "due_in_days": 5, "reason": "see how it went"})),
            says("Drafted a reply."),
        )


class ResumeTest(LoopTest):
    #: The prompt, four replies and four tool results.
    STEPS = 9

    def test_a_run_nobody_interrupts(self):
        run = self.say()
        with agent_model(*self.conversation_script()) as model, patch(REPLIER, return_value="Yes"):
            self.drain()
        self.assertEqual(self.finished(run)["outcome"], "Drafted a reply.")
        self.assertEqual(len(self.transcript(run)), self.STEPS)
        self.assertEqual(len(model.requests), 4)
        self.assertEqual(self.left(), {"message": 2, "approval": 1, "task": 2, "quote": 0, "invoice": 0})
        kinds = [s["kind"] for s in self.steps(run) if s["seq"] >= 1000]
        self.assertEqual(kinds, [
            "model_call", "tool_call", "tool_result", "model_call", "tool_call", "tool_result",
            "tool_call", "tool_result", "model_call", "tool_call", "tool_result", "model_call",
        ])
        shown = {(e["kind"], e["tool"]) for e in self.call("GET", "/overview").json()["activity"]}
        self.assertIn(("tool_result", "draft_reply"), shown)
        self.assertNotIn(("model_call", None), shown)
        ledger = self.rows("token_ledger", run_id=run)
        self.assertEqual([(r["role"], r["requests"], r["input_tokens"]) for r in ledger],
                         [("orchestrator", 1, 10)] * 4)
        self.assertAlmostEqual(float(self.run_of(run)["total_cost_usd"]), 4 * 20 / 1e6)

    def test_killed_after_any_step_it_goes_on_from_the_next(self):
        saved = Steps.saved
        for last in range(1, self.STEPS + 1):
            with self.subTest(killed_after=last):
                run, before = self.say(), self.left()
                done = []

                def dying(steps, message, **kw):
                    saved(steps, message, **kw)
                    done.append(message)
                    if len(done) == last:
                        raise Killed

                body = f"Noted {last}"  # the same message twice would not be logged twice
                script = list(self.conversation_script())
                script[1].tool_calls[0]["function"]["arguments"] = json.dumps(
                    {"thread_id": self.thread, "direction": "outbound", "body": body})
                with agent_model(*script) as model, \
                        patch(REPLIER, return_value="Yes") as writer:
                    with patch.object(Steps, "saved", dying):
                        self.dies()
                    self.assertEqual(len(self.transcript(run)), last)
                    self.drain()
                self.assertEqual(self.finished(run)["outcome"], "Drafted a reply.")
                self.assertEqual((len(model.requests), writer.call_count), (4, 1), "paid twice")
                self.assertEqual(len(self.transcript(run)), self.STEPS)
                after = self.left()
                self.assertEqual(after["message"] - before["message"], 1)
                self.assertEqual(after["approval"] - before["approval"], 1)
                self.assertEqual(len(self.rows("agent_run", id=run)), 1)

    def test_killed_before_any_step_is_saved_it_does_that_step_again(self):
        save = Steps.save
        for at in range(1, self.STEPS + 1):
            with self.subTest(killed_at=at):
                run, before = self.say(), self.left()
                tried = []

                def dying(steps, conn, message, **kw):
                    tried.append(message)
                    if len(tried) == at:
                        raise Killed
                    save(steps, conn, message, **kw)

                script = list(self.conversation_script())
                script[1].tool_calls[0]["function"]["arguments"] = json.dumps(
                    {"thread_id": self.thread, "direction": "outbound", "body": f"Noted {at}"})
                with agent_model(*script), patch(REPLIER, return_value="Yes"):
                    with patch.object(Steps, "save", dying):
                        self.dies()
                    self.assertEqual(len(self.transcript(run)), at - 1)
                    self.drain()
                self.finished(run)
                self.assertEqual(len(self.transcript(run)), self.STEPS)
                after = self.left()
                self.assertEqual(after["message"] - before["message"], 1)
                self.assertEqual(after["approval"] - before["approval"], 1)

    def test_the_next_attempt_says_so_in_the_trace_and_sorts_after(self):
        run = self.say()
        with agent_model(*self.conversation_script()), patch(REPLIER, side_effect=Killed):
            self.dies()
        with agent_model(*self.conversation_script()), patch(REPLIER, return_value="Yes"):
            self.drain()
        [picked_up] = [s for s in self.steps(run) if "Picked up" in (s["rationale"] or "")]
        self.assertEqual(picked_up["seq"], 2000)
        self.finished(run)

    def test_a_worker_that_lost_the_run_can_add_nothing_to_it(self):
        """It stalls inside a tool, its lease runs out, another worker takes
        the job and finishes it, and then the first one wakes up."""
        run = self.say()
        script = self.conversation_script()
        reports = []

        def stalls(*_, **__):
            self.lease_runs_out()
            with patch(REPLIER, return_value="The second worker's"):
                reports.extend(worker.drain(600, user_id=self.me).ran)
            return "The first worker's"

        with agent_model(*script) as model, patch(REPLIER, stalls):
            reports.extend(self.drain())
        self.assertEqual([r["status"] for r in reports], ["succeeded", "lost"])
        self.finished(run)
        [card] = self.rows("approval", user_id=self.me)
        self.assertEqual(card["payload"]["body"], "The second worker's")
        self.assertEqual(len(self.transcript(run)), self.STEPS)
        self.assertEqual(len(model.requests), 4)

    def test_nor_while_the_other_is_still_at_work(self):
        run = self.say()

        def stalls(*_, **__):
            self.another_worker_takes_it()
            return "The first worker's"

        with agent_model(*self.conversation_script()), patch(REPLIER, stalls), \
                self.assertNoLogs("clockwork.agent"):  # nothing broke
            [report] = self.drain()
        self.assertEqual(report["status"], "lost")
        self.assertEqual(self.rows("approval", user_id=self.me), [])
        self.assertEqual(self.transcript(run)[-1]["role"], "tool")
        self.assertEqual(len(self.transcript(run)), 5)
        self.assertEqual(self.run_of(run)["status"], "running")

    def test_a_step_is_taken_once_with_no_job_to_hold(self):
        run = self.run_row(self.me)
        first, second = Steps(run, self.me), Steps(run, self.me)
        with worker.as_user(self.me):
            with worker.transaction() as conn:
                first.save(conn, {"role": "user", "content": "one"})
            with self.assertRaises(LostRun), worker.transaction() as conn:
                second.save(conn, {"role": "user", "content": "two"})
        self.assertEqual(self.transcript(run), [{"role": "user", "content": "one"}])

    def test_an_answer_that_did_not_commit_is_not_gone_on_from(self):
        """The tool's transaction fails after its answer was saved in it."""
        run = self.say()

        def saves_then_fails(conn, result):
            save_result(conn, result)
            raise ValueError("could not commit")

        script = self.conversation_script()
        with agent_model(*script), patch(REPLIER, return_value="Yes"), \
                patch("clockwork.tools.batch_a.save_result", saves_then_fails):
            [report] = self.drain()
        self.assertEqual(report["status"], "dead")
        self.assertEqual([m["role"] for m in self.transcript(run)],
                         ["user", "assistant", "tool", "assistant"])
        self.assertEqual(self.left()["message"], 1)
        # A person retries it, and it goes on from there.
        self.post(f"/jobs/{report['job_id']}/retry")
        with agent_model(*script) as model, patch(REPLIER, return_value="Yes"):
            self.drain()
        self.finished(run)
        self.assertEqual(len(model.requests), 2)

    def test_the_run_cannot_be_taken_while_a_step_is_being_saved(self):
        """The lease is held until the step commits, so the next worker either
        sees the step or cannot start."""
        run = self.say()
        save, blocked = Steps.save, []

        def slow(steps, conn, message, **kw):
            save(steps, conn, message, **kw)
            with self.assertRaises(OperationalError):  # lock_timeout
                with self.db.transaction(force_rollback=True):
                    self.db.execute("set local lock_timeout = '200ms'")
                    self.db.execute(
                        "update job set status = 'queued', lease_until = null "
                        "where user_id = %s and status = 'leased'", [self.me])
            blocked.append(message["role"])

        with agent_model(says("Hello.")), patch.object(Steps, "save", slow):
            self.drain()
        self.finished(run)
        self.assertEqual(blocked, ["user", "assistant"])


class WritingToolTest(LoopTest):
    """Every tool that writes, killed after its transaction commits and before
    the loop hears back. The write is there; the next attempt must find its
    answer beside it and not run the tool again."""

    def setUp(self):
        super().setUp()
        self.lead = self.opportunity(self.me, title="Build it", fit_evidence={}, status="scored")
        self.accepted = self.quote(self.me, self.deal, status="accepted")
        _, other_deal = self.conversation(self.me)
        self.overdue = self.invoice(self.me, other_deal, status="sent", due_at=ago(days=3))
        _, self.unpriced = self.conversation(self.me)
        self.cases = {
            "log_message": {"thread_id": self.thread, "direction": "outbound", "body": "Noted"},
            "qualify_lead": {"deal_id": self.deal},
            "draft_reply": {"thread_id": self.thread},
            "schedule_task": {"kind": "k", "subject_type": "deal", "subject_id": self.deal,
                              "due_in_days": 2, "reason": "r"},
            "score_fit": {"opportunity_id": self.lead},
            "draft_pitch": {"opportunity_id": self.lead},
            "draft_quote": {"deal_id": self.unpriced},
            "draft_invoice": {"quote_id": self.accepted},
            "chase_payment": {"invoice_id": self.overdue},
        }

    @contextmanager
    def models(self):
        def money(*args, structured_output_model=None, **_):
            return quote_draft() if structured_output_model else "Please pay"

        score = LeadScore(score="hot", rationale="r", intent="an app")
        fit = BatchFitScores(scores=[PostingScore(posting=1, score=40, rationale="fine")])

        def talk(*args, structured_output_model=None, **_):
            return SimpleNamespace(structured_output=score) if structured_output_model else "Yes"

        with patch(REPLIER, talk), patch(QUOTER, money), patch(WRITER, return_value="Hello"), \
                patch(SCORER, return_value=SimpleNamespace(structured_output=fit)):
            yield

    def test_every_tool_is_here_or_only_reads(self):
        self.assertEqual(set(self.cases) | READ_ONLY, set(ALL_TOOLS))

    def test_a_write_and_its_answer_are_saved_together(self):
        use = Tool.__call__
        for name, arguments in self.cases.items():
            with self.subTest(name):
                run, returned = self.say(), []

                def runs_then_dies(tool, given):
                    returned.append(use(tool, given))
                    raise Killed

                script = (asks_for(call(name, arguments)), says("Done."))
                with agent_model(*script), self.models():
                    with patch.object(Tool, "__call__", runs_then_dies):
                        self.dies()
                    before = self.left()
                    with patch.object(Tool, "__call__", side_effect=AssertionError("ran again")):
                        self.drain()
                self.finished(run)
                self.assertEqual(self.left(), before)
                answer = self.transcript(run)[2]
                self.assertEqual(json.loads(answer["content"]),
                                 json.loads(json.dumps(returned[0], default=str)))


class DecisionTest(LoopTest):
    """What the loop does with what the model says."""

    def run_script(self, *replies) -> tuple[dict, list[dict], object]:
        run = self.say()
        with agent_model(*replies) as model, patch(REPLIER, return_value="Yes"):
            self.drain()
        return self.run_of(run), self.transcript(run), model

    def test_a_tool_that_says_no_tells_the_model_why(self):
        missing = "00000000-0000-0000-0000-000000000000"
        run, said, _ = self.run_script(
            asks_for(call("qualify_lead", {"deal_id": missing})), says("There is no such deal."))
        self.assertEqual(run["status"], "completed")
        self.assertEqual(said[2]["content"], f"Error: deal {missing} not found")
        [result] = [s for s in self.steps(run["id"]) if s["kind"] == "tool_result"]
        self.assertEqual((result["payload"], result["rationale"]),
                         ({"status": "error"}, f"deal {missing} not found"))

    def test_a_tool_there_is_not_and_arguments_that_do_not_fit(self):
        run, said, _ = self.run_script(
            asks_for(call("send_email", {}), call("get_thread", {}),
                     call("get_thread", '{"thread_id": "cut o')),
            says("Sorry."))
        self.assertEqual(run["status"], "completed")
        self.assertIn("no tool called send_email", said[2]["content"])
        self.assertIn("thread_id: Field required", said[3]["content"])
        self.assertIn("thread_id: Field required", said[4]["content"])
        # The next provider parses these, and refuses the lot if one is broken.
        self.assertEqual(said[1]["tool_calls"][2]["function"]["arguments"], "{}")

    def test_a_bug_in_a_tool_is_the_models_to_work_around(self):
        run = self.say()
        script = (asks_for(call("draft_reply", {"thread_id": self.thread})), says("I could not."))
        with agent_model(*script), patch(REPLIER, side_effect=KeyError("bug")), \
                self.assertLogs("clockwork.agent", "ERROR"):
            self.drain()
        self.assertEqual(self.finished(run)["outcome"], "I could not.")

    def test_no_capacity_inside_a_tool_is_waited_out(self):
        """It used to be told to the model, which said it could not draft a
        reply, and the run ended there as completed."""
        run = self.say()
        with agent_model(*self.conversation_script()) as model, \
                patch(REPLIER, side_effect=ProvidersUnavailable("full", 90)):
            [report] = self.drain()
            self.assertEqual(report["status"], "queued")
            self.assertGreaterEqual(report["retry_in_seconds"], 90)
            self.assertEqual(self.run_of(run)["status"], "running")
            self.hurry()
            with patch(REPLIER, return_value="Yes"):
                self.drain()
        self.finished(run)
        self.assertEqual(len(model.requests), 4)
        self.assertEqual(len(self.rows("approval", user_id=self.me)), 1)

    def test_markup_in_a_tools_name_is_dropped(self):
        _, said, _ = self.run_script(
            asks_for(call("get_thread<|channel|>json", {"thread_id": self.thread})), says("Read."))
        self.assertEqual(said[1]["tool_calls"][0]["function"]["name"], "get_thread")
        self.assertIn('"thread"', said[2]["content"])

    def test_a_signature_goes_back_with_its_call(self):
        signed = {"google": {"thought_signature": "abc"}}
        _, _, model = self.run_script(
            asks_for(call("get_thread", {"thread_id": self.thread}, extra_content=signed)),
            says("Read."))
        self.assertEqual(model.requests[1]["messages"][2]["tool_calls"][0]["extra_content"], signed)

    def test_calls_without_ids_get_one(self):
        nameless = call("get_thread", {"thread_id": self.thread}) | {"id": ""}
        _, said, _ = self.run_script(asks_for(nameless), says("Read."))
        self.assertTrue(said[1]["tool_calls"][0]["id"])
        self.assertEqual(said[1]["tool_calls"][0]["id"], said[2]["tool_call_id"])

    def test_a_run_going_in_circles_is_told_to_stop(self):
        again = asks_for(call("get_thread", {"thread_id": self.thread}))
        for limit, value, replies in (("MAX_REPLIES", 3, 3), ("MAX_TOKENS", 30, 3)):
            with self.subTest(limit), patch.object(loop, limit, value):
                # It asks for a tool even then, and is not given one.
                last = asks_for(call("get_thread", {"thread_id": self.thread}))
                run, said, model = self.run_script(*[again] * (replies - 1), last)
                self.assertEqual(run["status"], "completed")
                self.assertEqual(len(model.requests), replies)
                self.assertEqual([r["tool_choice"] for r in model.requests],
                                 [None] * (replies - 1) + ["none"])
                self.assertEqual(model.requests[-1]["messages"][-1]["content"], loop.WRAP_UP)
                self.assertNotIn("tool_calls", said[-1])

    def test_an_answer_with_nothing_in_it_leaves_the_label(self):
        run, _, _ = self.run_script(says("  "))
        self.assertEqual((run["status"], run["outcome"]), ("completed", "Reading a message"))


class ScheduledRunTest(LoopTest):
    """A check-in opens its own run, so a later attempt has to find it."""

    def setUp(self):
        super().setUp()
        self.insert("message", user_id=self.me, thread_id=self.thread, direction="outbound", body="Hi")
        # The key draft_reply arms, so drafting moves this very task.
        self.task = self.insert(
            "task", user_id=self.me, kind="follow_up", subject_type="thread",
            subject_id=self.thread, due_at=ago(hours=1), payload={"reason": "quiet"},
            idempotency_key=f"follow_up:thread:{self.thread}",
        )
        self.script = (
            asks_for(call("draft_reply", {"thread_id": self.thread})), says("Drafted a nudge."))

    def runs(self) -> list[dict]:
        return self.rows("agent_run", user_id=self.me)

    def test_the_second_attempt_finishes_the_first_ones_run(self):
        """Killed after the reply was drafted, which moved the task on. The
        next attempt used to see only that, and left the run failed."""
        saved = Steps.saved

        def dying(steps, message, **kw):
            saved(steps, message, **kw)
            if message["role"] == "tool":
                raise Killed

        with agent_model(*self.script) as model, patch(REPLIER, return_value="Still there?"):
            with patch.object(Steps, "saved", dying):
                self.dies()
            [report] = self.drain()
        self.assertEqual((report["status"], report["run_status"]), ("succeeded", "completed"))
        [run] = self.runs()
        self.assertEqual((run["status"], run["outcome"], run["error"]),
                         ("completed", "Drafted a nudge.", None))
        self.assertEqual(len(model.requests), 2)
        self.assertEqual(len(self.rows("approval", user_id=self.me)), 1)
        self.assertEqual(self.row("task", id=self.task)["status"], "pending", "re-armed by the draft")

    def test_a_rate_limit_and_then_the_same_run(self):
        status = []

        def writes(*_, **__):
            status.append(self.runs()[0]["status"])
            return "Still there?"

        with agent_model(ProvidersUnavailable("full", 90), *self.script) as model, \
                patch(REPLIER, writes):
            [report] = self.drain()
            self.assertEqual(report["status"], "queued")
            self.assertEqual(self.runs()[0]["status"], "running", "waiting, not failed")
            self.hurry()
            self.drain()
        [run] = self.runs()
        self.assertEqual((run["status"], run["outcome"]), ("completed", "Drafted a nudge."))
        self.assertEqual(len(model.requests), 3)
        self.assertEqual(status, ["running"])
        waited, *rest = [s["seq"] for s in self.steps(run["id"])]
        self.assertEqual((waited, rest), (1000, [2000, 2001, 2002, 2003]))

    def test_a_worker_that_lost_the_run_does_not_close_it(self):
        def fails(*_, **__):
            self.another_worker_takes_it()
            raise PASSING

        def finishes(*args, **kw):
            answer = loop.run_loop(*args, **kw)
            self.another_worker_takes_it()
            return answer

        for name, lost in (
            ("fails", patch(REPLIER, fails)),
            ("finishes", patch("clockwork.agent.run_loop", finishes)),
        ):
            with self.subTest(name), agent_model(*self.script), \
                    patch(REPLIER, return_value="Still there?"), lost:
                [report] = self.drain()
                self.assertEqual(report["status"], "lost")
                self.assertEqual(self.runs()[0]["status"], "running")
            self.lease_runs_out()

    def test_nor_open_one_that_was_given_up_on(self):
        """The last attempt stalls before it begins, and is written off."""
        with agent_model(PASSING):
            self.drain()
        self.hurry()
        self.db.execute("update job set max_attempts = 2 where user_id = %s", [self.me])

        def late(*args, **kw):
            self.lease_runs_out()
            with worker.as_user(self.me), worker.transaction() as conn:
                worker._reap(conn)
            return resume_run(*args, **kw)

        with agent_model(*self.script), patch("clockwork.scheduler.resume_run", late):
            [report] = self.drain()
        self.assertEqual(report["status"], "lost")
        self.assertEqual(self.runs()[0]["status"], "failed")
