"""A worker that is killed mid-job, for test_chaos.py. Not a test itself.

    python -m tests.integration.chaos_worker <workspace id> [thread id]

Drains one workspace with the model faked, and freezes the moment its run
records the first step, which for a payment check is right after the
reminder is saved. Given a thread, it works an agent run that drafts a reply
there, and freezes right after the draft is saved. It prints CHAOS-READY and
waits there to be killed.
"""

import sys
import time
from unittest.mock import patch

import tests  # noqa: F401  -- points the settings at the local stack first
from clockwork import worker
from clockwork.runs import RunRecord
from clockwork.steps import Steps
from tests.scripted import agent_model, asks_for, call

READY = "CHAOS-READY"


def freeze(self, text, **kw):
    print(READY, flush=True)
    time.sleep(600)


def freeze_after_the_tool(self, message, **kw):
    self.messages.append(message)
    if message["role"] == "tool":
        freeze(self, None)


def main() -> None:
    worker.LEASE_SECONDS = 2.0
    worker.RENEW_EVERY_SECONDS = 0.5
    if len(sys.argv) > 2:
        with agent_model(asks_for(call("draft_reply", {"thread_id": sys.argv[2]}))), \
                patch("clockwork.tools.batch_a.invoke_model", return_value="Yes, I can."), \
                patch.object(Steps, "saved", freeze_after_the_tool):
            worker.drain(600, user_id=sys.argv[1], worker="chaos")
        return
    with patch("clockwork.tools.money.invoke_model", return_value="A gentle reminder."), \
            patch.object(RunRecord, "step", freeze):
        worker.drain(600, user_id=sys.argv[1], worker="chaos")


if __name__ == "__main__":
    main()
