"""Delivering what a person approved.

Carrying out an approval writes a letter to the outbox, in the same transaction
as everything else it does (executor.py), and queues a
`deliver_letter` job. This is that job. How the letter goes was fixed when it
was approved (letters.py):

- `stub` records the message as sent and transmits nothing: the freelancer
  sends it themselves, from the job board or their own inbox.
- `gmail` sends it from the Gmail account the workspace connected.

A passing failure is retried by the worker, a limit is waited out, and any
other marks the letter, its approval and its run as failed, and leaves the
job on the dead letter list, where it can be retried. A letter approved for
Gmail is never quietly recorded instead.

Sending once. A worker can die between Gmail accepting a letter and that
being recorded, and the job is then run again. So the letter is saved as a
Gmail draft first, the draft's id is recorded, and only then is the draft
sent. Gmail removes a draft when it sends it, so the next attempt can tell:

- the draft is there: it was not sent, so send that same draft;
- it is gone, and the letter is among the sent messages: it went out;
- it is gone and the letter is not there: somebody deleted the draft, or
  Sent was cleared. Nobody can say, so a person is asked to look, and their
  retry writes a new draft.

A worker that dies between saving a draft and recording it leaves a stray
draft behind and never a second email. See docs/adr/0014-gmail-send.md.
"""

from . import gmail, letters, mailbox
from .context import next_event_seq
from .db import Conn, transaction
from .repo import approvals, invoices, jobs, mailboxes, outbox, runs, suppressions, threads
from .retry import TryLater

OPTED_OUT = "This person asked not to get email from you."


class Unsendable(Exception):
    """Why this letter will not go out as it is, fit to show a person."""


class LostLease(RuntimeError):
    """Another worker has this job now, so this one must not send."""


def send(letter: dict) -> str:
    """Hand over a letter the freelancer sends themselves. Returns the name
    of what carried it."""
    return "stub"  # recorded, not transmitted -- see the module docstring


def _no_longer_wanted(conn: Conn, letter: dict, user_id: str) -> str | None:
    """Why this letter should not go out after all, if so: a payment reminder
    whose invoice was settled between the approval and now. Usually a second
    apart, but a letter can also wait out retries, or be retried by hand."""
    if letter["action_type"] != "send_payment_chase":
        return None
    invoice = invoices.settled_or_not(conn, letter["invoice_id"], user_id=user_id)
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


def _reserve(conn: Conn, letter: dict, user_id: str) -> dict:
    """The mailbox to send from, with the letter counted against its day."""
    box = mailboxes.lock(conn, user_id=user_id)
    if box is None:
        raise Unsendable("Gmail was disconnected before this went out. Reconnect it, then retry this.")
    if letter["draft_id"] and letter["sent_from"] != box["email"]:
        # The draft is in a mailbox we can no longer look into.
        raise Unsendable(
            f"This was being sent from {letter['sent_from']}, and Gmail is now connected to "
            f"{box['email']}. Reconnect {letter['sent_from']} and retry this."
        )
    wait = mailboxes.seconds_until_room(
        conn, user_id=user_id, cap=box["daily_cap"], letter_id=letter["id"]
    )
    if wait is not None:
        raise TryLater(
            f"Gmail has sent the daily limit of {box['daily_cap']} for the last 24 hours.",
            retry_after=max(1.0, wait), free=True,
        )
    outbox.begin_sending(conn, letter["id"], user_id=user_id, sent_from=box["email"])
    return box


def _keep_draft(job: dict, letter: dict, draft_id: str | None) -> None:
    """Record the draft, and that this worker still has the job: the last
    thing before sending."""
    with transaction() as conn:
        if not jobs.hold(conn, job["id"], user_id=job["user_id"], fence=job["attempts"]):
            raise LostLease(f"job {job['id']} went to another worker")
        outbox.set_draft(conn, letter["id"], user_id=job["user_id"], draft_id=draft_id)


def _write_draft(box: gmail.Gmail, letter: dict, user_id: str) -> str:
    with transaction() as conn:
        thread_id = outbox.gmail_thread(
            conn, letter["thread_id"], user_id=user_id, sent_from=letter["sent_from"],
            subject=letters.base_subject(letter["subject"]),
        )
    # A thread deleted in Gmail cannot be replied to: start another.
    reply_to_id = box.last_message_id(thread_id) if thread_id else None
    mime = letters.compose(
        letter, user_id=user_id, sent_from=letter["sent_from"], reply_to_id=reply_to_id
    )
    return box.create_draft(mime, thread_id=thread_id if reply_to_id else None)


def _send_by_gmail(job: dict, letter: dict, box: gmail.Gmail, *, wanted: bool) -> dict | None:
    """The sent message. Safe to run again after dying anywhere in it. When
    it is not `wanted` any more: None, unless it had already gone."""
    draft_id = letter["draft_id"]
    if draft_id and not box.draft_exists(draft_id):
        sent = box.sent_with(letters.LETTER_HEADER, letter["id"])
        if sent:
            return sent
        _keep_draft(job, letter, None)
        raise Unsendable(
            "The draft of this left Gmail before Clockwork saw it sent. Look in your Sent "
            "folder: if it isn't there, retry this to send it again."
        )
    if draft_id and not wanted:
        _keep_draft(job, letter, None)
        box.delete_draft(draft_id)
        return None
    if not draft_id:
        draft_id = _write_draft(box, letter, job["user_id"])
    _keep_draft(job, letter, draft_id)
    return box.send_draft(draft_id)


def _transmit(job: dict, letter: dict, grant: str, *, wanted: bool) -> dict | None:
    user_id = job["user_id"]
    try:
        return _send_by_gmail(job, letter, mailbox.open_mailbox(user_id, grant), wanted=wanted)
    except gmail.Lapsed:
        with transaction() as conn:
            mailboxes.mark_lapsed(conn, user_id=user_id, refresh_token=grant)
        raise
    except gmail.Missing as exc:
        # The draft was there a moment ago. Look again before saying anything.
        raise TryLater("Gmail lost sight of the draft while sending it") from exc


def _not_sent(conn: Conn, job: dict, letter: dict, reason: str) -> dict:
    _withdraw(conn, letter, job["user_id"])
    _note(conn, job, reason)
    return {"outcome": f"Not sent: {reason}"}


def deliver(job: dict) -> dict:
    """A `deliver_letter` job. Safe to run again: a letter already sent or
    withdrawn is left alone."""
    user_id, letter_id = job["user_id"], job["payload"]["letter_id"]
    grant = None
    with transaction() as conn:
        letter = outbox.to_deliver(conn, letter_id, user_id=user_id)
        if letter["status"] in ("sent", "withdrawn"):
            return {}
        # Things that changed since the approval. A letter with a draft may
        # have gone out before they did, which only Gmail can say.
        settled = _no_longer_wanted(conn, letter, user_id)
        opted_out = letter["transport"] == "gmail" and suppressions.includes(
            conn, user_id=user_id, email=letter["to_email"]
        )
        if settled and not letter["draft_id"]:
            return _not_sent(conn, job, letter, settled)
        if opted_out and not letter["draft_id"]:
            raise Unsendable(OPTED_OUT)
        if letter["transport"] == "gmail":
            box = _reserve(conn, letter, user_id)
            letter["sent_from"], grant = box["email"], box["refresh_token"]

    if grant is None:
        via, said = send(letter), "Recorded as sent on the conversation"
        sent: dict | None = {}
    else:
        via, said = "gmail", f"Sent from {letter['sent_from']} to {letter['to_email']}"
        sent = _transmit(job, letter, grant, wanted=not (settled or opted_out))

    with transaction() as conn:
        if sent is None:
            if settled:
                return _not_sent(conn, job, letter, settled)
            raise Unsendable(OPTED_OUT)
        approvals.mark_executed(conn, letter["approval_id"], user_id=user_id)
        outbox.mark_sent(
            conn, letter_id, user_id=user_id, via=via,
            gmail_message_id=sent.get("id"), gmail_thread_id=sent.get("threadId"),
        )
        _note(conn, job, said)
    return {}


def gave_up(conn: Conn, job: dict, error: str) -> None:
    """The job is dead: say so on the letter and its approval."""
    approval_id = outbox.mark_failed(
        conn, job["payload"]["letter_id"], user_id=job["user_id"], error=error
    )
    if approval_id:
        approvals.mark_failed(conn, approval_id, user_id=job["user_id"])
