"""What an approved message looks like as an email: how it goes, to whom,
under what subject, and the bytes.

The approval card and the approval itself both ask `route`, so what the card
says will happen is what happens.
"""

import re
from dataclasses import asdict, dataclass
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formataddr
from html import escape

from . import formatting
from .mailbox import web_url
from .tools.approvals import Refused

#: Marks a message with the letter it is, so one already sent can be told.
LETTER_HEADER = "X-Clockwork-Letter"

#: One plain address and nothing else. Addresses come from a public form: a
#: list, a display name or a line break there must not reach a header.
_ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")


def clean_address(raw: str | None) -> str | None:
    address = (raw or "").strip()
    return address if len(address) <= 254 and _ADDRESS.fullmatch(address) else None


@dataclass(frozen=True)
class Route:
    transport: str  # 'gmail', or 'stub': recorded, for the freelancer to send
    to_email: str | None = None
    subject: str | None = None
    sent_from: str | None = None
    #: Why Clockwork does not send this one itself.
    why_not: str | None = None
    #: Why it may not go out at all, for now.
    blocked: str | None = None


def base_subject(subject: str) -> str:
    return subject.removeprefix("Re: ")


def _subject(card: dict) -> str:
    """Each quote and invoice gets a subject, and so a Gmail thread, of its
    own; reminders go on the invoice's. A reply goes on the latest one."""
    sender = " ".join((card["sender_name"] or "").split())
    by = f" from {sender}" if sender else ""
    # Newest first, without their "Re: ".
    earlier = [base_subject(s) for s in card["sent_subjects"] or []]
    action = card["action_type"]
    if action == "send_email":
        subject = earlier[0] if earlier else "Your message" + (f" to {sender}" if sender else "")
    elif action == "send_quote":
        subject = f"Quote{by}"
    else:
        number = " ".join(str((card["state_diff"] or {}).get("invoice") or "").split())
        subject = f"Invoice {number}{by}" if number else f"Invoice{by}"
    return f"Re: {subject}" if subject in earlier else subject


def route(card: dict) -> Route:
    """How this approval would go out right now. `card` is the approval with
    what `repo.approvals` joins to it: the contact, the mailbox, the list of
    people who opted out."""
    to_email = clean_address(card["contact_email"])
    if card["opted_out"]:
        return Route("stub", to_email, blocked=(
            f"{card['contact_email']} asked not to get email from you. "
            "Remove them from the list in Settings if that has changed."
        ))
    if card["mailbox_email"] is None:
        return Route("stub", to_email, why_not="Gmail isn't connected.")
    if to_email is None:
        why = "isn't one plain email address" if card["contact_email"] else "has no email address"
        return Route("stub", why_not=f"This conversation {why}.")
    if card["mailbox_status"] != "connected":
        return Route("stub", to_email, blocked=(
            "Gmail needs reconnecting. Reconnect or disconnect it in Settings first."
        ))
    return Route("gmail", to_email, _subject(card), card["mailbox_email"])


JOINED = (
    "contact_email", "sender_name", "mailbox_email", "mailbox_status", "opted_out", "sent_subjects",
    "opened_thread",
)


def with_delivery(card: dict) -> dict:
    """The approval as the inbox shows it, saying how it would go out."""
    return {k: v for k, v in card.items() if k not in JOINED} | {"delivery": asdict(route(card))}


def checked_route(card: dict) -> Route:
    chosen = route(card)
    if chosen.blocked:
        raise Refused(chosen.blocked)
    return chosen


def opt_out_url(user_id: str, letter_id: str) -> str:
    return f"{web_url()}/stop/{user_id}/{letter_id}"


def compose(letter: dict, *, user_id: str, sent_from: str, reply_to_id: str | None) -> bytes:
    """The message Gmail is given. Gmail adds the date and the Message-ID."""
    message = EmailMessage(policy=SMTP)
    message["From"] = formataddr((" ".join((letter["sender_name"] or "").split()), sent_from))
    message["To"] = letter["to_email"]
    message["Subject"] = letter["subject"]
    message[LETTER_HEADER] = letter["id"]
    if reply_to_id:
        message["In-Reply-To"] = reply_to_id
        message["References"] = reply_to_id
    body = letter["body"].rstrip()
    stop = opt_out_url(user_id, letter["id"])
    message.set_content(f"{formatting.plain(body)}\n\n--\nDon't want email from me? {stop}\n")
    if formatting.has_markdown(body):  # else plain text says it all
        message.add_alternative(
            f"<div>{formatting.html(body)}<p>--<br>\n"
            f"Don't want email from me? <a href=\"{escape(stop)}\">{escape(stop)}</a></p></div>\n",
            subtype="html",
        )
    return message.as_bytes()
