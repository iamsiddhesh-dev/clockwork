"""Delivering what a person approved.

Approving a card writes a letter to the outbox, in the same transaction as
everything else the approval does (executor.py), and queues a
`deliver_letter` job. This is that job: it hands the letter to a transport
and records that it went.

The only transport so far records the message as sent and transmits
nothing: the freelancer sends it themselves, from the job board or their own
inbox. A real one takes `send`'s place, and may raise: a passing failure is
retried by the worker, any other marks the letter, its approval and its run
as failed, and leaves the job on the dead letter list, where it can be
retried.

Delivery is at least once. The letter's status stops a second attempt from
sending what the first is known to have sent, but a worker that dies between
the transport accepting a letter and that being recorded sends it again. So
a transport that transmits must use the letter's id to recognise a repeat.
"""

from .context import next_event_seq
from .db import Conn, transaction
from .repo import approvals, invoices, outbox, runs, threads


def send(letter: dict) -> str:
    """Hand the letter over. Returns the name of what carried it."""
    return "stub"  # recorded, not transmitted -- see the module docstring


def _no_longer_wanted(conn: Conn, letter: dict, user_id: str) -> str | None:
    """Why this letter should not go out after all, if so: a payment reminder
    whose invoice was settled between the approval and now. Usually a second
    apart, but a letter can also wait out retries, or be retried by hand."""
    if letter["action_type"] != "send_payment_chase":
        return None
    invoice = invoices.get(conn, letter["invoice_id"], user_id=user_id)
    if invoice is None or invoice["status"] == "sent":
        return None
    return f"invoice {invoice['number']} is {invoice['status']!r} -- the reminder was not sent"


def _withdraw(conn: Conn, letter: dict, user_id: str) -> None:
    """Leave no trace that the reminder went out, since it did not."""
    approvals.mark_rejected(conn, letter["approval_id"], user_id=user_id)
    invoices.forget_chase(conn, letter["invoice_id"], user_id=user_id)
    outbox.mark_withdrawn(conn, letter["id"], user_id=user_id)
    if letter["message_id"]:
        threads.remove_message(conn, letter["message_id"], user_id=user_id)


def _note(conn: Conn, job: dict, text: str) -> None:
    runs.log_event(
        conn, user_id=job["user_id"], run_id=job["payload"]["run_id"], seq=next_event_seq() or 0,
        kind="decision", tool_name=None, payload={}, rationale=text,
        latency_ms=None, input_tokens=None, output_tokens=None, cost_usd=None,
    )


def deliver(job: dict) -> dict:
    """A `deliver_letter` job. Safe to run again: a letter already sent or
    withdrawn is left alone."""
    user_id, letter_id = job["user_id"], job["payload"]["letter_id"]
    with transaction() as conn:
        letter = outbox.to_deliver(conn, letter_id, user_id=user_id)
        if letter["status"] in ("sent", "withdrawn"):
            return {}
        reason = _no_longer_wanted(conn, letter, user_id)
        if reason:
            _withdraw(conn, letter, user_id)
            _note(conn, job, reason)
            return {"outcome": f"Not sent: {reason}"}

    via = send(letter)

    with transaction() as conn:
        approvals.mark_executed(conn, letter["approval_id"], user_id=user_id)
        outbox.mark_sent(conn, letter_id, user_id=user_id, via=via)
        _note(conn, job, "Recorded as sent on the conversation" if via == "stub" else f"Sent by {via}")
    return {}


def gave_up(conn: Conn, job: dict, error: str) -> None:
    """The job is dead: say so on the letter and its approval."""
    approval_id = outbox.mark_failed(
        conn, job["payload"]["letter_id"], user_id=job["user_id"], error=error
    )
    if approval_id:
        approvals.mark_failed(conn, approval_id, user_id=job["user_id"])
