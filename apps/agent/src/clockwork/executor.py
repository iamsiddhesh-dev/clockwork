"""Carries out what a person approved.

An approval-gated tool only ever queues an `approval` row -- it never
performs the side effect itself. Once a human approves it (via the API),
this module does.

Everything an approval changes happens in one transaction: the message, the
quote or invoice, the deal, the next check-in, the approval's own status, the
run that records it, and a letter in the outbox with the job that will
deliver it. If any step fails none of it happened and the approval is still
`pending`, so the same click can simply be tried again.

The approval is then `approved`, and becomes `executed` once its letter is
delivered (delivery.py), or `failed` if it could not be. This is the only
place that adds a letter, which is what makes the approval gate hold.
"""

from datetime import datetime

from . import letters
from .clock import now as clock_now
from .db import Conn
from .repo import approvals, deals, invoices, opportunities, outbox, quotes, runs, threads
from .runs import queue_run, record_step
from .tools.money import INVOICE_CHASE_INTERVAL_DAYS, QUOTE_CHASE_DAYS
from .tools.scheduling import write_task


class NotPending(Exception):
    """Someone already decided on this approval."""

    def __init__(self, status: str):
        super().__init__(f"approval is {status}, not pending")


def _execute_send_email(conn: Conn, approval: dict) -> dict:
    payload = approval["payload"]
    thread_id = payload["thread_id"]
    message = threads.add_message(
        conn, thread_id, user_id=approval["user_id"], direction="outbound", body=payload["body"]
    )
    return {"message_id": message["id"], "thread_id": thread_id}


def _execute_send_pitch(conn: Conn, approval: dict) -> dict:
    """Approving an outbound pitch is what turns a *sourced posting* into
    a real client relationship.

    This is the join between the outbound half (opportunity) and the
    inbound half that already existed (thread / message / deal): once the
    pitch goes out, there is a conversation to track, so it gets a thread
    with the pitch as its first outbound message and a deal at stage
    `new`. Everything already built -- qualify_lead, draft_reply, the
    follow-up ladder -- then works on it unchanged when someone replies.

    Note there is no contact email: none of the public feeds expose one
    (you apply via the posting's own link). `contact_email` is therefore
    honestly null rather than invented, and the opportunity URL is
    carried on the thread so a human can actually send it.
    """
    payload = approval["payload"]
    user_id = approval["user_id"]
    opportunity_id = payload["opportunity_id"]

    opp = opportunities.lock(conn, opportunity_id, user_id=user_id)
    thread_id = threads.create(
        conn,
        user_id=user_id,
        channel="outbound_pitch",
        contact_name=opp.get("author") or payload.get("opportunity_title"),
    )
    message = threads.add_message(
        conn, thread_id, user_id=user_id, direction="outbound", body=payload["body"]
    )
    deal_id = deals.create(
        conn,
        user_id=user_id,
        thread_id=thread_id,
        source="outbound_pitch",
        intent=payload.get("opportunity_title"),
    )
    opportunities.mark_converted(conn, opportunity_id, user_id=user_id, deal_id=deal_id)

    return {
        "message_id": message["id"],
        "thread_id": thread_id,
        "deal_id": deal_id,
        "opportunity_url": payload.get("opportunity_url"),
    }


# The money executors below each log an outbound message on the deal's thread,
# so the follow-up ladder, get_thread and the Run Trace see money
# correspondence exactly as they see any other message.


def _execute_send_quote(conn: Conn, approval: dict) -> dict:
    """Approving a quote is what turns a conversation into a number the
    freelancer is committed to.

    The quote row already exists (draft_quote wrote it); this marks it
    sent, moves the deal to `quoted`, and -- the part that matters -- puts
    a check-in on the calendar. An unanswered quote is the single most
    common place freelance money quietly dies, and nothing else in the
    system would ever look at it again.
    """
    payload = approval["payload"]
    user_id = approval["user_id"]
    quote_id = payload["quote_id"]

    quotes.mark_sent(conn, quote_id, user_id=user_id)
    message = threads.add_message(
        conn, payload["thread_id"], user_id=user_id, direction="outbound", body=payload["body"]
    )
    deals.mark_quoted(conn, payload["deal_id"], user_id=user_id, total=payload.get("total"))
    task_id = write_task(
        conn,
        user_id=user_id,
        kind="quote_chase",
        subject_type="quote",
        subject_id=quote_id,
        due_in_days=QUOTE_CHASE_DAYS,
        reason=(
            "A quote was sent on this deal. Check whether the client has responded; "
            "if they've gone quiet, nudge once rather than letting the quote expire "
            "unanswered."
        ),
    )

    return {"message_id": message["id"], "quote_id": quote_id, "follow_up_task_id": task_id}


def _execute_send_invoice(conn: Conn, approval: dict) -> dict:
    """Issue the invoice and arm the chaser.

    `due_at` was computed when the invoice was drafted, but `issued_at`
    is stamped here, at the moment it actually goes out -- a draft that
    sat in the inbox for two days was not issued two days ago. The chase
    task is armed for the day after it falls due: chasing on the due date
    itself reads as distrust, and never chasing at all is how invoices
    age into bad debt.
    """
    payload = approval["payload"]
    user_id = approval["user_id"]
    invoice_id = payload["invoice_id"]

    invoice = invoices.mark_sent(conn, invoice_id, user_id=user_id)
    message = threads.add_message(
        conn, payload["thread_id"], user_id=user_id, direction="outbound", body=payload["body"]
    )

    days_until_due = 0.0
    if invoice["due_at"]:
        delta = datetime.fromisoformat(invoice["due_at"]) - clock_now(user_id, conn)
        days_until_due = max(delta.total_seconds() / 86400, 0.0)
    task_id = write_task(
        conn,
        user_id=user_id,
        kind="invoice_chase",
        subject_type="invoice",
        subject_id=invoice_id,
        due_in_days=days_until_due + 1,
        reason=(
            f"Invoice {invoice['number']} was issued and falls due on "
            f"{str(invoice['due_at'])[:10]}. Check whether it has been paid; if "
            "not, draft the next reminder."
        ),
    )

    return {
        "message_id": message["id"],
        "invoice_id": invoice_id,
        "number": invoice["number"],
        "chase_task_id": task_id,
    }


def _execute_send_payment_chase(conn: Conn, approval: dict) -> dict:
    """Send a reminder, advance the escalation counter, and re-arm.

    `chase_count` advances *here* rather than when the reminder was
    drafted: a chase the human read and rejected shouldn't make the next
    one angrier. And the next check-in is armed unconditionally, because
    the one thing worse than chasing an invoice is chasing it twice and
    then forgetting about it.
    """
    payload = approval["payload"]
    user_id = approval["user_id"]
    invoice_id = payload["invoice_id"]

    # Re-check at the last possible moment, with the invoice locked so it
    # cannot be marked paid between this check and the message. Marking an
    # invoice paid rejects any pending chase for it, but a reminder drafted
    # just as the payment landed would still get this far.
    current = invoices.lock(conn, invoice_id, user_id=user_id)
    if current["status"] != "sent":
        return {
            "skipped": True,
            "invoice_id": invoice_id,
            "reason": (
                f"invoice {current['number']} is {current['status']!r} -- not "
                "chasing it. Nothing was sent."
            ),
        }

    invoices.record_chase(conn, invoice_id, user_id=user_id)
    message = threads.add_message(
        conn, payload["thread_id"], user_id=user_id, direction="outbound", body=payload["body"]
    )
    task_id = write_task(
        conn,
        user_id=user_id,
        kind="invoice_chase",
        subject_type="invoice",
        subject_id=invoice_id,
        due_in_days=INVOICE_CHASE_INTERVAL_DAYS,
        reason=(
            "A payment reminder was sent on this invoice. Check whether it has been "
            "paid before sending another; if it's still outstanding, escalate."
        ),
    )

    return {"message_id": message["id"], "invoice_id": invoice_id, "next_chase_task_id": task_id}


EXECUTORS = {
    "send_email": _execute_send_email,
    "send_pitch": _execute_send_pitch,
    "send_quote": _execute_send_quote,
    "send_invoice": _execute_send_invoice,
    "send_payment_chase": _execute_send_payment_chase,
}


#: What each action is called, for the trace and the Runs list.
ACTION_VERBS = {
    "send_email": "Send a reply",
    "send_pitch": "Send a pitch",
    "send_quote": "Send a quote",
    "send_invoice": "Send an invoice",
    "send_payment_chase": "Send a payment reminder",
}


def approval_label(action_type: str) -> str:
    return f"You approved: {ACTION_VERBS.get(action_type, action_type)}"


def _executed_line(action_type: str, result: dict) -> str:
    """What approving actually changed, in plain words."""
    if result.get("skipped"):
        return str(result.get("reason") or "skipped, nothing sent")
    return {
        "send_pitch": "conversation opened, deal created, follow-up in 4 days",
        "send_email": "reply recorded on the thread, follow-up scheduled",
        "send_quote": "quote marked sent, deal moved to quoted, check-in in 5 days",
        "send_invoice": "invoice marked sent, payment check scheduled for after it is due",
        "send_payment_chase": "reminder recorded, next check in 7 days",
    }.get(action_type, "done")


def execute_approval(conn: Conn, approval: dict) -> dict:
    """Do what a pending approval says, in the caller's transaction, which
    holds a lock on it. Any error must undo the whole transaction.

    Returns the approval's new status, what changed, and the run that records
    the decision. It stays open until the letter is delivered.
    """
    user_id, approval_id, action = approval["user_id"], approval["id"], approval["action_type"]
    executor = EXECUTORS.get(action)
    if executor is None:
        raise ValueError(f"no executor registered for action_type={action!r}")
    # Refuses, before anything is done, a letter that may not go out.
    route = letters.checked_route(approvals.card(conn, approval_id, user_id=user_id))
    result = executor(conn, approval)
    outcome = f"{approval_label(action)} — {_executed_line(action, result)}"

    if result.get("skipped"):
        status = "executed"
        approvals.mark_executed(conn, approval_id, user_id=user_id)
        run_id = runs.start(conn, user_id=user_id, trigger_type="manual", trigger_ref=approval_id)
    else:
        status = "approved"
        approvals.mark_approved(conn, approval_id, user_id=user_id)
        letter_id = outbox.add(
            conn, user_id=user_id, approval_id=approval_id, message_id=result["message_id"],
            transport=route.transport, to_email=route.to_email, subject=route.subject,
        )
        run_id = queue_run(
            conn, user_id=user_id, kind="deliver_letter", label=outcome, trigger_ref=approval_id,
            payload={"letter_id": letter_id}, idempotency_key=f"deliver:{approval_id}",
        )
    # A run of its own, so the decision shows up in Runs and on the Overview.
    record_step(conn, run_id, user_id=user_id, seq=1, text=outcome, tool=action, payload={"result": result})
    if result.get("skipped"):
        runs.complete(conn, run_id, user_id=user_id, outcome=outcome)
    return {"status": status, "run_id": run_id, "result": result}
