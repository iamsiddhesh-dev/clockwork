"""Kill a worker mid-job and check the job still happens, once.

A real process runs a due payment check and is killed (SIGKILL, or
TerminateProcess on Windows: no `finally`, no rollback from the client)
after the reminder is saved and before the job is closed. Its lease then
runs out, another drain takes the job over, and the second attempt must find
the reminder already waiting instead of drafting another. The same for an agent
run, killed after its tool drafted a reply: the second attempt goes on from
there.
"""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

from clockwork import worker
from tests.integration.chaos_worker import READY
from tests.integration.test_reads import ReadTest, ago
from tests.scripted import agent_model, says

AGENT = Path(__file__).resolve().parents[2]


class ChaosTest(ReadTest):
    def start_worker(self, *more: str) -> tuple[subprocess.Popen, threading.Event, list[str]]:
        env = os.environ | {"PYTHONPATH": os.pathsep.join([str(AGENT / "src"), str(AGENT)])}
        child = subprocess.Popen(
            [sys.executable, "-m", "tests.integration.chaos_worker", self.me, *more],
            cwd=AGENT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        self.addCleanup(child.stdout.close)
        self.addCleanup(lambda: child.poll() is None and child.kill())  # runs first
        ready, output = threading.Event(), []

        def read():
            for line in child.stdout:
                output.append(line)
                if READY in line:
                    ready.set()

        threading.Thread(target=read, daemon=True).start()
        return child, ready, output

    def wait_for_lease_to_run_out(self, job: str) -> None:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self.row("job", id=job)["lease_until"] is None or self.db.execute(
                "select lease_until < now() as out from job where id = %s", [job]
            ).fetchone()["out"]:
                return
            time.sleep(0.2)
        self.fail("the dead worker's lease never ran out")

    def reminders(self, invoice: str) -> list[dict]:
        return self.db.execute(
            "select * from approval where action_type = 'send_payment_chase' "
            "and payload->>'invoice_id' = %s", [invoice]
        ).fetchall()

    def test_a_worker_killed_mid_job_leaves_exactly_one_reminder(self):
        _, deal = self.conversation(self.me, intent="site")
        invoice = self.invoice(self.me, deal, status="sent", due_at=ago(days=3))
        task = self.task(self.me, "invoice_chase", ago(hours=1), subject_type="invoice",
                         subject_id=invoice)

        child, ready, output = self.start_worker()
        self.assertTrue(ready.wait(60), "".join(output) or "the worker never got that far")
        child.kill()
        child.wait(10)

        job = self.db.execute("select * from job where payload->>'task_id' = %s", [task]).fetchone()
        self.assertEqual((job["status"], job["attempts"]), ("leased", 1))
        self.assertEqual(len(self.reminders(invoice)), 1, "the first attempt saved its reminder")
        self.wait_for_lease_to_run_out(job["id"])

        with patch("clockwork.tools.money.invoke_model",
                   side_effect=AssertionError("drafted a second reminder")):
            done = worker.drain(600, user_id=self.me)

        self.assertEqual(done.reaped, 1)
        [second] = done.ran
        self.assertEqual((second["status"], second["attempt"]), ("succeeded", 2))
        self.assertIn("already waiting", second["outcome"])
        self.assertEqual(len(self.reminders(invoice)), 1, "and the second did not add one")
        self.assertEqual(self.row("task", id=task)["status"], "done")
        runs = self.db.execute(
            "select status, error from agent_run where job_id = %s order by started_at", [job["id"]]
        ).fetchall()
        self.assertEqual([r["status"] for r in runs], ["failed", "completed"])
        self.assertIn("lease ran out", runs[0]["error"])

    def test_an_agent_run_killed_after_its_draft_goes_on_from_there(self):
        self.insert("profile", user_id=self.me, name="Sam")
        thread, _ = self.conversation(self.me)
        res = self.post(f"/threads/{thread}/messages", json={"body": "Can you start?"})
        run = res.json()["run_id"]

        child, ready, output = self.start_worker(thread)
        self.assertTrue(ready.wait(60), "".join(output) or "the worker never got that far")
        child.kill()
        child.wait(10)
        self.assertEqual(len(self.rows("approval", user_id=self.me)), 1)
        self.wait_for_lease_to_run_out(self.row("agent_run", id=run)["job_id"])

        # Its script has no reply for a transcript without one, so starting
        # over would answer without drafting and pass for the wrong reason.
        with agent_model(AssertionError("started over"), says("Drafted a reply.")), \
                patch("clockwork.tools.batch_a.invoke_model",
                      side_effect=AssertionError("drafted a second reply")):
            done = worker.drain(600, user_id=self.me)
        [second] = done.ran
        self.assertEqual((second["status"], second["attempt"]), ("succeeded", 2))
        self.assertEqual(self.row("agent_run", id=run)["outcome"], "Drafted a reply.")
        self.assertEqual(len(self.rows("approval", user_id=self.me)), 1)
