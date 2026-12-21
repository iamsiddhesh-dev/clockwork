"""A worker that is killed mid-job, for test_chaos.py. Not a test itself.

    python -m tests.integration.chaos_worker <workspace id>

Drains one workspace with the model faked, and freezes the moment its run
records the first step, which for a payment check is right after the
reminder is saved. It prints CHAOS-READY and waits there to be killed.
"""

import sys
import time
from unittest.mock import patch

import tests  # noqa: F401  -- points the settings at the local stack first
from clockwork import worker
from clockwork.runs import RunRecord

READY = "CHAOS-READY"


def freeze(self, text, **kw):
    print(READY, flush=True)
    time.sleep(600)


def main() -> None:
    worker.LEASE_SECONDS = 2.0
    worker.RENEW_EVERY_SECONDS = 0.5
    with patch("clockwork.tools.money.invoke_model", return_value="A gentle reminder."), \
            patch.object(RunRecord, "step", freeze):
        worker.drain(600, user_id=sys.argv[1], worker="chaos")


if __name__ == "__main__":
    main()
