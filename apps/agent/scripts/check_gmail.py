"""Does the real Gmail behave the way delivery.py relies on?

    PYTHONPATH=src python scripts/check_gmail.py --account <workspace id>

Sends two short emails from the workspace's connected Gmail to itself, and
checks what Google's documentation leaves open: that a sent draft cannot be
sent again, that our own header survives, how soon a sent message is listed,
and that an answer joins its thread. Needs DATABASE_URL and the Google
settings of the deployment the mailbox was connected on (.env.example).
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid

from clockwork import gmail, letters, mailbox


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--account", required=True)
    user = parser.parse_args().account

    sealed = mailbox.sealed_grant(user)
    if sealed is None:
        sys.exit("this workspace has no Gmail connected")
    box = mailbox.open_mailbox(user, sealed)
    address = box.address()
    failed = False

    def check(what: str, ok: bool, note: object = "") -> None:
        nonlocal failed
        failed |= not ok
        print(f"{'ok  ' if ok else 'FAIL'} {what} {note}")

    def draft(thread_id: str | None = None, reply_to_id: str | None = None) -> tuple[str, str]:
        letter = {
            "id": str(uuid.uuid4()), "to_email": address, "sender_name": "Clockwork check",
            "subject": f"{'Re: ' if thread_id else ''}Clockwork check", "body": "A test, sent to yourself.",
        }
        mime = letters.compose(letter, user_id=user, sent_from=address, reply_to_id=reply_to_id)
        return letter["id"], box.create_draft(mime, thread_id=thread_id)

    letter_id, draft_id = draft()
    check("a new draft can be found", box.draft_exists(draft_id))
    sent = box.send_draft(draft_id)
    started = time.monotonic()
    check("a sent draft is gone", not box.draft_exists(draft_id))
    try:
        box.send_draft(draft_id)
        check("a sent draft cannot be sent again", False, "it was sent twice")
    except gmail.Missing:
        check("a sent draft cannot be sent again", True)

    found = box.sent_with(letters.LETTER_HEADER, letter_id)
    first_look = found is not None
    while found is None and time.monotonic() - started < 30:
        time.sleep(1)
        found = box.sent_with(letters.LETTER_HEADER, letter_id)
    check(
        "the sent message is listed with our header", found is not None,
        "at the first look" if first_look else f"after {time.monotonic() - started:.0f}s",
    )
    check("it is the message the send answered with", bool(found) and found["id"] == sent["id"])

    named = box.last_message_id(sent["threadId"])
    check("its Message-ID can be read", named is not None)
    _, answer = draft(sent["threadId"], named)
    check("an answer joins the thread", box.send_draft(answer)["threadId"] == sent["threadId"])
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
