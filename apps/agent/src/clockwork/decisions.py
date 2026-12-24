"""A yes or a no to a card, and taking either back.

A yes is held for `HOLD_SECONDS` before anything happens. Approving marks the
card `held` and queues a `carry_out` job for when the hold ends; that job does
what the card says (executor.py) and queues the letter's delivery. Until it
has, nothing else has changed, so an undo only has to put the card back.

Holding the letter alone would not do: an approval also marks the quote sent,
moves the deal and writes on the conversation, and an undo after that would
leave a quote marked sent that never went.

The undo and the job race. Both take the job's row first and then the card's,
so one waits for the other and then sees what it did:

- the undo first: the card is waiting again and the job is gone, or, if a
  worker already had it, it finds the card is not its to carry out;
- the job first: the undo is told it is too late.

A card names the one job that may carry it out (`held_job`), so a job left
over from a yes that was taken back cannot act on a later one and cut its hold
short. The hold is kept in the database, not in the page, so closing the tab
neither sends sooner nor loses the yes. See docs/adr/0021-hold-before-sending.md.
"""

from . import letters
from .db import Conn, transaction
from .delivery import LostLease
from .executor import ACTION_VERBS, EXECUTORS, approval_label, execute_approval
from .repo import approvals, deals, invoices, jobs, opportunities, quotes, runs, threads
from .runs import queue_run, record_step

#: How long a yes can be taken back for.
HOLD_SECONDS = 10.0

#: What a card that could not be carried out says, when the reason is ours.
BROKE = "Something went wrong and nothing was sent. You can approve it again."


class TooLate(Exception):
    """Why a decision can no longer be taken back, fit to show a person."""


def approve(conn: Conn, approval: dict) -> dict:
    """Hold a pending approval the caller has locked. Returns the run to
    follow, which ends when the letter is delivered."""
    user_id, approval_id, action = approval["user_id"], approval["id"], approval["action_type"]
    if action not in EXECUTORS:
        raise ValueError(f"no executor registered for action_type={action!r}")
    # Said now, while they are looking, and checked again when it is done.
    letters.checked_route(approvals.card(conn, approval_id, user_id=user_id))
    run_id = queue_run(
        conn, user_id=user_id, kind="carry_out", label=approval_label(action),
        trigger_ref=approval_id, payload={"approval_id": approval_id},
        run_in_seconds=HOLD_SECONDS,
    )
    until = approvals.mark_held(
        conn, approval_id, user_id=user_id, run_id=run_id, seconds=HOLD_SECONDS
    )
    return {"status": "held", "run_id": run_id, "held_until": until, "held_for": HOLD_SECONDS}


def carry_out(job: dict) -> dict:
    """A `carry_out` job. Safe to run again: everything it does is one
    transaction, after which the card is no longer held."""
    user_id, approval_id = job["user_id"], job["payload"]["approval_id"]
    with transaction() as conn:
        if not jobs.hold(conn, job["id"], user_id=user_id, fence=job["attempts"]):
            raise LostLease(f"job {job['id']} went to another worker")
        approval = approvals.lock(conn, approval_id, user_id=user_id)
        if approval["status"] == "held" and str(approval["held_job"]) == str(job["id"]):
            return execute_approval(conn, approval, run_id=job["payload"]["run_id"])
    if approval["status"] == "rejected":
        # A reminder whose invoice was marked paid during the hold.
        return {"outcome": "Not sent: it was called off before it went"}
    # Carried out by an attempt that died before it could say so, or taken
    # back while this one was starting. Either way the run is not ours to end.
    return {"handed_on": approval["status"] != "executed"}


def gave_up(conn: Conn, job: dict, error: str) -> None:
    """It could not be carried out, so nothing happened: the card waits again,
    with the reason. That is where to try again, so the job is not kept."""
    approval_id, user_id = job["payload"]["approval_id"], job["user_id"]
    approval = approvals.lock(conn, approval_id, user_id=user_id)
    if approval["status"] == "held" and str(approval["held_job"]) == str(job["id"]):
        refused = error.removeprefix("Refused: ")
        approvals.mark_waiting(
            conn, approval_id, user_id=user_id, error=refused if refused != error else BROKE
        )
    jobs.call_off(conn, job["id"], user_id=user_id)


def take_back(conn: Conn, approval_id: str, *, user_id: str) -> dict:
    """Undo a yes still held, or a no. The card waits for a decision again."""
    held_job = approvals.get(conn, approval_id, user_id=user_id)["held_job"]
    if held_job:
        jobs.lock(conn, held_job, user_id=user_id)
    approval = approvals.lock(conn, approval_id, user_id=user_id)
    status = approval["status"]
    if status == "pending":  # asked twice
        return {"status": "pending"}
    if status == "held":
        if approval["held_job"] != held_job:
            raise TooLate("This was decided again a moment ago. Try once more.")
        _take_back_yes(conn, approval)
    elif status == "rejected":
        _take_back_no(conn, approval)
    else:
        raise TooLate("It has already gone out.")
    approvals.mark_waiting(conn, approval_id, user_id=user_id)
    return {"status": "pending"}


def call_off_held(conn: Conn, card: dict, *, user_id: str, why: str) -> None:
    """A held card was turned down by something other than an undo. Its job is
    forgotten and its run says why, so neither is left waiting. The caller
    locked the job before the card."""
    run_id = runs.of_job(conn, card["held_job"], user_id=user_id)
    if run_id:
        _record(conn, run_id, card | {"user_id": user_id}, why, verb="cancel")
    jobs.call_off(conn, card["held_job"], user_id=user_id)


def _said(action: str) -> str:
    return ACTION_VERBS.get(action, action)


def _take_back_yes(conn: Conn, approval: dict) -> None:
    user_id, action = approval["user_id"], approval["action_type"]
    run_id = runs.of_job(conn, approval["held_job"], user_id=user_id)
    if run_id:
        outcome = f"You approved, then took it back: {_said(action)} — nothing was sent"
        _record(conn, run_id, approval, outcome, verb="undo")
    jobs.call_off(conn, approval["held_job"], user_id=user_id)


def _take_back_no(conn: Conn, approval: dict) -> None:
    """A no closed the draft, and something may have taken its place since."""
    user_id, action, payload = approval["user_id"], approval["action_type"], approval["payload"]
    replaced = "Something newer has taken its place."
    if action == "send_quote":
        quote = quotes.lock(conn, payload["quote_id"], user_id=user_id)
        deals.lock(conn, quote["deal_id"], user_id=user_id)
        if quotes.open_for_deal(conn, quote["deal_id"], user_id=user_id):
            raise TooLate(replaced)
        quotes.reopen_draft(conn, quote["id"], user_id=user_id)
    elif action == "send_invoice":
        invoice = invoices.get(conn, payload["invoice_id"], user_id=user_id)
        if invoice and invoice["quote_id"]:
            quotes.lock(conn, invoice["quote_id"], user_id=user_id)
            if invoices.live_for_quote(conn, invoice["quote_id"], user_id=user_id):
                raise TooLate(replaced)
        invoices.reopen_draft(conn, payload["invoice_id"], user_id=user_id)
    elif action == "send_payment_chase":
        invoice = invoices.lock(conn, payload["invoice_id"], user_id=user_id)
        if invoice["status"] != "sent":
            raise TooLate(f"Invoice {invoice['number']} is {invoice['status']}.")
        if approvals.has_live_reminder(conn, user_id=user_id, invoice_id=invoice["id"]):
            raise TooLate(replaced)
    elif action == "send_pitch":
        lead = opportunities.lock(conn, payload["opportunity_id"], user_id=user_id)
        if approvals.standing_pitch(conn, user_id=user_id, opportunity_id=payload["opportunity_id"]):
            raise TooLate(replaced)
        if lead["status"] in ("new", "scored"):
            opportunities.mark_pitched(conn, lead["id"], user_id=user_id)
    elif action == "send_email":
        threads.lock(conn, payload["thread_id"], user_id=user_id)
        if approvals.has_pending_reply(conn, user_id=user_id, thread_id=payload["thread_id"]):
            raise TooLate(replaced)
    run_id = runs.start(conn, user_id=user_id, trigger_type="manual", trigger_ref=approval["id"])
    _record(
        conn, run_id, approval, f"You brought back: {_said(action)} — it waits for you again",
        verb="restore",
    )


def reject(conn: Conn, approval: dict) -> dict:
    """Turn down a pending approval the caller has locked."""
    user_id, approval_id, action = approval["user_id"], approval["id"], approval["action_type"]
    approvals.mark_rejected(conn, approval_id, user_id=user_id)
    _close_draft(conn, approval)
    run_id = runs.start(conn, user_id=user_id, trigger_type="manual", trigger_ref=approval_id)
    _record(
        conn, run_id, approval, f"You rejected: {_said(action)} — nothing was sent", verb="reject"
    )
    return {"status": "rejected"}


def _close_draft(conn: Conn, approval: dict) -> None:
    """A rejected card leaves nothing to send, and a draft left open would
    stop the deal being quoted, or the quote invoiced, again. A lead would go
    on saying its pitch is ready."""
    payload, user_id = approval["payload"], approval["user_id"]
    if approval["action_type"] == "send_quote" and payload.get("quote_id"):
        quotes.void_draft(conn, payload["quote_id"], user_id=user_id)
    elif approval["action_type"] == "send_invoice" and payload.get("invoice_id"):
        invoices.void_draft(conn, payload["invoice_id"], user_id=user_id)
    elif approval["action_type"] == "send_pitch" and payload.get("opportunity_id"):
        opportunities.pitch_turned_down(conn, payload["opportunity_id"], user_id=user_id)


def _record(conn: Conn, run_id: str, approval: dict, outcome: str, *, verb: str) -> None:
    """Close the run that says what the person decided. The step is not named
    for the action alone: the screens read that as an approval."""
    user_id = approval["user_id"]
    record_step(
        conn, run_id, user_id=user_id, seq=1, text=outcome,
        tool=f"{verb}_{approval['action_type']}",
    )
    runs.complete(conn, run_id, user_id=user_id, outcome=outcome)

