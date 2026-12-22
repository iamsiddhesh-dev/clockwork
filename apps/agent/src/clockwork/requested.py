"""Work a person started with a button, done by the worker.

The route opens a run, queues a job that names it and answers `202` with the
run's id (`runs.queue_run`); the screen follows the run. These are the jobs.
Each returns `{"outcome": ...}`, the line the run ends with, and each must be
safe to run twice (worker.py).
"""

from .runs import RunRecord
from .tools.money import chase_payment_for


def chase_invoice(job: dict) -> dict:
    """A `chase_invoice` job: draft the next payment reminder now. Run again,
    it finds the reminder it drafted waiting for approval and stops."""
    payload = job["payload"]
    result = chase_payment_for(payload["invoice_id"])
    if result.get("action") == "chase_drafted":
        outcome = (
            f"Drafted a payment reminder ({result.get('days_overdue')} days overdue) "
            "— waiting for your approval"
        )
    else:
        outcome = f"Nothing to chase: {result.get('reason')}"
    RunRecord(payload["run_id"], job["user_id"]).step(outcome, tool="chase_payment")
    return {"outcome": outcome}
