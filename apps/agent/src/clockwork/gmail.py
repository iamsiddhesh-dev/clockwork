"""Google's side: the sign-in that grants a mailbox, and the Gmail calls.

Only this module talks to Google. It knows nothing of letters or workspaces;
delivery.py and inbox.py decide what to do with what it answers. Failures come out as one
of four things, by what to do about them:

- `TryLater` (retry.py): it will pass. A limit that says "slow down" costs
  the job no attempt; an outage or a dead line does.
- `Lapsed`: Google no longer accepts this grant. Only reconnecting helps.
- `Missing`: no such draft or thread.
- `GmailError`: refused, and it would be again.

No message carries a token: these end up on the letter and the run.
"""

from __future__ import annotations

import base64
import hashlib
import re
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

import httpx

from .config import settings
from .retry import TryLater

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://gmail.googleapis.com/gmail/v1/users/me"

#: Drafts and sending, and reading (which tells whether a letter went out).
SCOPES = (
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.readonly",
)
TIMEOUT = httpx.Timeout(20.0, connect=5.0)
#: One delivery stops calling Google after this long. Under the job's timeout
#: (worker.py), so it never calls once its lease may have gone to another.
SESSION_SECONDS = 60.0
#: Waits when Google says to slow down without saying for how long.
SLOW_DOWN_SECONDS = 60.0
SENDING_LIMIT_SECONDS = 3600.0
#: How many of the newest sent messages are looked through for a letter.
RECENT_SENT = 25

RATE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "RATE_LIMIT_EXCEEDED"}
SCOPE_REASONS = {"insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}

#: Swapped by tests for one that never leaves the process.
transport: httpx.BaseTransport | None = None


class GmailError(Exception):
    """Google refused, and would again."""


class Lapsed(GmailError):
    """The grant is gone: revoked, expired, or missing a permission."""

    def __init__(self) -> None:
        super().__init__(
            "Google no longer lets Clockwork use this Gmail account. "
            "Reconnect it in Settings, then retry this."
        )


class Missing(GmailError):
    """No such draft or thread in this mailbox."""


def _request(method: str, url: str, doing: str, **kw: Any) -> dict:
    try:
        with httpx.Client(timeout=TIMEOUT, transport=transport) as http:
            res = http.request(method, url, **kw)
    except httpx.TransportError as exc:
        raise TryLater(f"No answer from Google while {doing} ({type(exc).__name__})") from exc
    if res.is_success:
        return res.json() if res.content else {}
    raise _refusal(res, doing)


def _refusal(res: httpx.Response, doing: str) -> Exception:
    try:
        error = res.json().get("error")
    except ValueError:
        error = None
    if isinstance(error, dict):  # the gmail api
        message = str(error.get("message") or "")
        reasons = {
            str(e.get("reason")) for e in [*(error.get("errors") or []), *(error.get("details") or [])]
        }
    else:  # the token endpoint, or an error page
        message, reasons = str(error or ""), {str(error)}

    if "invalid_grant" in reasons or res.status_code == 401 and "invalid_client" not in reasons:
        return Lapsed()
    if res.status_code == 403 and reasons & SCOPE_REASONS:
        return Lapsed()
    if res.status_code == 429 or res.status_code == 403 and reasons & RATE_REASONS:
        return TryLater(
            "Gmail asked us to slow down.", retry_after=_asked_wait(res, message), free=True
        )
    said = f"Google answered {res.status_code} while {doing}: {message[:300]}"
    if res.status_code >= 500:
        return TryLater(said)
    return Missing(said) if res.status_code == 404 else GmailError(said)


def _asked_wait(res: httpx.Response, message: str) -> float:
    """Seconds until Google says to come back: a header, or a time in the
    message ("Retry after 2026-12-22T10:00:00.000Z")."""
    header = res.headers.get("retry-after", "")
    if header.isdigit():
        return float(header)
    named = re.search(r"retry after (\d{4}-\d\d-\d\dT[\d:.]+)Z", message, re.I)
    if named:
        until = datetime.fromisoformat(named[1]).replace(tzinfo=timezone.utc)
        return max(1.0, (until - datetime.now(timezone.utc)).total_seconds())
    return SENDING_LIMIT_SECONDS if "sending" in message.lower() else SLOW_DOWN_SECONDS


# ── granting access ─────────────────────────────────────────────────────


def consent_url(*, state: str, verifier: str, redirect_uri: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return f"{AUTHORIZE_URL}?" + urlencode(
        {
            "client_id": settings.google_client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            # A refresh token, every time: google gives one only on the first
            # consent unless it is asked again.
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
        }
    )


def _token(doing: str, **fields: str) -> dict:
    client = {
        "client_id": settings.google_client_id or "",
        "client_secret": settings.google_client_secret or "",
    }
    return _request("POST", TOKEN_URL, doing, data=client | fields)


def exchange(*, code: str, verifier: str, redirect_uri: str) -> dict:
    """The tokens behind the code Google sent the browser back with."""
    return _token(
        "connecting Gmail", grant_type="authorization_code", code=code,
        code_verifier=verifier, redirect_uri=redirect_uri,
    )


def revoke(refresh_token: str) -> None:
    _request("POST", REVOKE_URL, "disconnecting Gmail", data={"token": refresh_token})


# ── the mailbox ─────────────────────────────────────────────────────────


class Gmail:
    """One mailbox, for one short piece of work."""

    def __init__(self, access_token: str):
        self._headers = {"Authorization": f"Bearer {access_token}"}
        self._until = time.monotonic() + SESSION_SECONDS

    @classmethod
    def open(cls, refresh_token: str) -> Gmail:
        granted = _token("signing in to Gmail", grant_type="refresh_token", refresh_token=refresh_token)
        return cls(granted["access_token"])

    def _call(self, method: str, path: str, doing: str, **kw: Any) -> dict:
        if time.monotonic() > self._until:
            raise TryLater(f"Gmail was too slow while {doing}")
        return _request(method, API + path, doing, headers=self._headers, **kw)

    def address(self) -> str:
        return self._call("GET", "/profile", "reading the address")["emailAddress"]

    def create_draft(self, mime: bytes, *, thread_id: str | None) -> str:
        message = {"raw": base64.urlsafe_b64encode(mime).decode()}
        if thread_id:
            message["threadId"] = thread_id
        return self._call("POST", "/drafts", "saving the draft", json={"message": message})["id"]

    def draft_exists(self, draft_id: str) -> bool:
        try:
            self._call("GET", f"/drafts/{draft_id}", "looking for the draft", params={"format": "minimal"})
        except Missing:
            return False
        return True

    def delete_draft(self, draft_id: str) -> None:
        try:
            self._call("DELETE", f"/drafts/{draft_id}", "deleting the draft")
        except Missing:
            pass

    def send_draft(self, draft_id: str) -> dict:
        """The sent message, `id` and `threadId`. `Missing` if the draft is
        gone, which is also how a draft already sent looks."""
        return self._call("POST", "/drafts/send", "sending", json={"id": draft_id})

    def sent_with(self, header: str, value: str) -> dict | None:
        """The recently sent message carrying this header, if there is one.

        Reads the newest sent messages instead of searching: Gmail's search
        does not cover custom headers, and what was sent a moment ago may not
        be searchable yet.
        """
        listed = self._call(
            "GET", "/messages", "looking through Sent",
            params={"labelIds": "SENT", "maxResults": RECENT_SENT},
        )
        for found in listed.get("messages", []):
            message = self._call(
                "GET", f"/messages/{found['id']}", "looking through Sent",
                params={"format": "metadata", "metadataHeaders": header},
            )
            if headers_of(message).get(header.lower()) == value:
                return message
        return None

    def last_message_id(self, thread_id: str) -> str | None:
        """The Message-ID of the newest message in a thread, which a reply
        must name to join it. None if the thread is gone."""
        try:
            thread = self._call(
                "GET", f"/threads/{thread_id}", "reading the thread",
                params={"format": "metadata", "metadataHeaders": "Message-ID"},
            )
        except Missing:
            return None
        ids = [
            headers_of(m).get("message-id")
            for m in thread.get("messages", [])
            if "DRAFT" not in m.get("labelIds", [])
        ]
        return next((i for i in reversed(ids) if i), None)


    # ── reading ─────────────────────────────────────────────────────────

    def history_id(self) -> str:
        """Where the mailbox is now, to read on from."""
        return str(self._call("GET", "/profile", "reading the mailbox")["historyId"])

    def added_since(self, history_id: str) -> tuple[list[tuple[str, list[dict]]], str]:
        """Messages that arrived after `history_id`, oldest first, grouped by
        the history record that names them, and where the mailbox is now.
        Each message is `id`, `threadId` and `labelIds`, nothing of what it
        says. `Missing` if Gmail no longer keeps history from that far back.
        """
        records: list[tuple[str, list[dict]]] = []
        page: dict = {}
        while True:
            listed = self._call(
                "GET", "/history", "looking for replies",
                params={"startHistoryId": history_id, "historyTypes": "messageAdded", **page},
            )
            records += [
                (str(r["id"]), [added["message"] for added in r.get("messagesAdded", [])])
                for r in listed.get("history", [])
            ]
            if not listed.get("nextPageToken"):
                return records, str(listed["historyId"])
            page = {"pageToken": listed["nextPageToken"]}

    def headers(self, message_id: str, names: tuple[str, ...]) -> dict:
        """A message without its body: ids, labels, date and these headers."""
        return self._call(
            "GET", f"/messages/{message_id}", "reading a message",
            params={"format": "metadata", "metadataHeaders": list(names)},
        )

    def message(self, message_id: str) -> dict:
        """A whole message, attachments named but not downloaded."""
        return self._call(
            "GET", f"/messages/{message_id}", "reading a message", params={"format": "full"}
        )

    def thread_messages(self, thread_id: str) -> list[dict]:
        """`id`, `threadId` and `labelIds` of each. None if the thread is gone."""
        try:
            thread = self._call(
                "GET", f"/threads/{thread_id}", "reading a thread", params={"format": "minimal"}
            )
        except Missing:
            return []
        return thread.get("messages", [])

    def thread_of(self, rfc_message_id: str) -> str | None:
        """The Gmail thread of the message with this Message-ID header."""
        listed = self._call(
            "GET", "/messages", "looking up a message",
            params={"q": f"rfc822msgid:{rfc_message_id}", "maxResults": 1},
        )
        return next((m["threadId"] for m in listed.get("messages", [])), None)


def headers_of(message: dict) -> dict[str, str]:
    listed = (message.get("payload") or {}).get("headers") or []
    return {h["name"].lower(): h["value"] for h in listed}
