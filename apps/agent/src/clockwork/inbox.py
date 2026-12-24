"""Reading a client's answer out of the connected Gmail.

This is the `check_mail` job, queued every few minutes for each mailbox
(db/023). It asks Gmail what arrived since last time, and keeps only answers
to letters Clockwork sent from that account: a message is matched by its Gmail
thread, or else by the Message-ID it says it replies to. Anything else in the
inbox is left alone, and its body is never asked for.

A kept message goes on its conversation and queues the agent to draft an
answer, in one transaction. The draft waits for approval like any other.

Safe to run again, as every job must be: a Gmail message is stored once, and
the cursor is moved only past what has been dealt with.

See docs/adr/0015-gmail-receive.md.
"""

import logging
import re
from datetime import datetime, timezone
from email.utils import parseaddr

from . import gmail, mail_text, mailbox
from .db import connection, transaction
from .letters import LETTER_HEADER, clean_address
from .repo import approvals, deals, jobs, mailboxes, outbox, threads
from .runs import queue_conversation_run, reply_prompt

logger = logging.getLogger("clockwork.inbox")

#: What is read of a message before deciding whether it is ours to read.
HEADERS = (
    "From", "In-Reply-To", "References", "Auto-Submitted", "Precedence", "X-Autoreply",
    LETTER_HEADER,
)
#: With no cursor to read on from, the latest threads letters went out on are
#: looked at, this many of them.
RECOVER_THREADS = 50

#: What a check that found nothing ends with. Someone may be watching it.
NOTHING_NEW = "Nothing new"

_MESSAGE_ID = re.compile(r"<[^<>\s\"]+@[^<>\s\"]+>")


def check(job: dict) -> dict:
    """A `check_mail` job."""
    user_id = job["user_id"]
    with connection() as conn:
        box = mailboxes.to_check(conn, user_id=user_id)
        if box is None or box["status"] != "connected":
            return {}
        ours = outbox.gmail_threads(conn, user_id=user_id, sent_from=box["email"])
    try:
        kept = _catch_up(user_id, box, mailbox.open_mailbox(user_id, box["refresh_token"]), ours)
    except gmail.Lapsed:
        with transaction() as conn:
            mailboxes.mark_lapsed(conn, user_id=user_id, refresh_token=box["refresh_token"])
        return {"outcome": "Gmail needs reconnecting"}
    except gmail.GmailError as exc:
        # Refused, and would be again: the next check asks afresh, and a dead
        # job every few minutes would help nobody.
        logger.warning("could not check a mailbox: %s", exc)
        return {"outcome": str(exc)}
    return {"outcome": f"{kept} new" if kept else NOTHING_NEW, "found": kept}


def _save_cursor(user_id: str, box: dict, history_id: str) -> None:
    with connection() as conn:
        mailboxes.checked(
            conn, user_id=user_id, refresh_token=box["refresh_token"], history_id=history_id
        )


def _catch_up(user_id: str, box: dict, google: gmail.Gmail, ours: dict[str, str]) -> int:
    """Read on from the cursor. Returns how many messages were kept."""
    if not ours:  # nothing sent from here yet, so nothing can be an answer
        _save_cursor(user_id, box, google.history_id())
        return 0
    records = None
    if box["history_id"]:
        try:
            records, latest = google.added_since(box["history_id"])
        except gmail.Missing:
            logger.warning("Gmail no longer has the history from here; reading the threads")
    if records is None:
        # Taken first, so what arrives while the threads are read is seen next time.
        latest = google.history_id()
        kept = sum(
            _take(user_id, google, ref, ours)
            for thread_id in list(ours)[:RECOVER_THREADS]
            for ref in google.thread_messages(thread_id)
        )
    else:
        kept = 0
        for record_id, refs in records:
            kept += sum(_take(user_id, google, ref, ours) for ref in refs)
            # So a check that runs out of time goes on from here, not the start.
            _save_cursor(user_id, box, record_id)
    _save_cursor(user_id, box, latest)
    return kept


def _not_incoming(labels: list[str]) -> bool:
    """A draft, something binned, or something the freelancer sent. Their own
    mail to themselves is in the inbox too, and is incoming."""
    return bool({"DRAFT", "SPAM", "TRASH"} & set(labels)) or (
        "SENT" in labels and "INBOX" not in labels
    )


def _automatic(headers: dict[str, str]) -> bool:
    """A bounce, an out-of-office, a mailing: not the client writing."""
    sender = parseaddr(headers.get("from", ""))[1].lower()
    return (
        sender.split("@")[0] in ("mailer-daemon", "postmaster")
        or headers.get("auto-submitted", "no").strip().lower() != "no"
        or headers.get("precedence", "").strip().lower() in ("bulk", "junk", "auto_reply")
        or "x-autoreply" in headers
    )


def _replied_to(google: gmail.Gmail, headers: dict[str, str], ours: dict[str, str]) -> str | None:
    """The conversation of the message this says it answers, for a client who
    changed the subject, which starts a new Gmail thread."""
    named = _MESSAGE_ID.findall(headers.get("in-reply-to", "")) or _MESSAGE_ID.findall(
        headers.get("references", "")
    )[-1:]
    if not named:
        return None
    try:
        return ours.get(google.thread_of(named[0]) or "")
    except gmail.Lapsed:
        raise
    except gmail.GmailError as exc:
        # Anyone can write to this mailbox and name whatever they like. One
        # that Google will not search for is not one of ours, and stopping
        # here would stop every later answer too.
        logger.warning("could not look up what a message replies to: %s", exc)
        return None


def _take(user_id: str, google: gmail.Gmail, ref: dict, ours: dict[str, str]) -> bool:
    """Keep this message if it is a client's answer not kept before."""
    if _not_incoming(ref.get("labelIds", [])):
        return False
    with connection() as conn:
        if threads.has_received(conn, ref["id"], user_id=user_id):
            return False
    try:
        head = google.headers(ref["id"], HEADERS)
        headers = gmail.headers_of(head)
        if _not_incoming(head.get("labelIds", [])) or LETTER_HEADER.lower() in headers:
            return False  # or one of our own letters, sent to this same address
        thread_id = ours.get(head["threadId"]) or _replied_to(google, headers, ours)
        if thread_id is None or _automatic(headers):
            return False
        message = google.message(ref["id"])
    except gmail.Missing:  # deleted since it was listed
        return False
    return _keep(
        user_id, thread_id, message, gmail_id=ref["id"],
        sender=clean_address(parseaddr(headers.get("from", ""))[1]),
    )


def _keep(
    user_id: str, thread_id: str, message: dict, *, gmail_id: str, sender: str | None
) -> bool:
    sent_at = datetime.fromtimestamp(int(message.get("internalDate", 0)) / 1000, timezone.utc)
    body = mail_text.body_of(message)
    with transaction() as conn:
        approvals.lock_pending_replies(conn, user_id=user_id, thread_id=thread_id)
        threads.lock(conn, thread_id, user_id=user_id)
        received = threads.add_received(
            conn, thread_id, user_id=user_id, body=body, gmail_message_id=gmail_id,
            sender=sender, sent_at=sent_at,
        )
        if received is None:
            return False
        approvals.put_aside_replies(conn, user_id=user_id, thread_id=thread_id)
        # Three emails in a row are one thing to answer.
        if not jobs.run_not_started(conn, user_id=user_id, kind="run_agent", trigger_ref=thread_id):
            deal_id = deals.for_thread(conn, thread_id, user_id=user_id)
            queue_conversation_run(
                conn, user_id=user_id, thread_id=thread_id,
                prompt=reply_prompt(thread_id, deal_id, how=" by email"),
            )
    return True
