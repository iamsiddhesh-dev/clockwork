"""A Gmail that lives in this process, for tests and measurements.

It keeps drafts, sent messages and threads the way Gmail documents them:
sending a draft removes it and makes a message with an id of its own. Calls
can be made to fail, or to kill the caller before or after they took effect.
"""

import base64
import json
from contextlib import contextmanager
from email import message_from_bytes
from email.policy import default
from unittest.mock import patch
from urllib.parse import parse_qs

import httpx
from cryptography.fernet import Fernet

from clockwork import gmail
from clockwork.config import settings

ADDRESS = "sam@studio.example"
GRANTED = " ".join(gmail.SCOPES)


class Died(BaseException):
    """The worker's process ended here. Not an Exception: nothing handles it."""


def refusal(status: int, reason: str, message: str = "no", **headers: str) -> httpx.Response:
    return httpx.Response(
        status, headers=headers,
        json={"error": {"code": status, "message": message, "errors": [{"reason": reason}]}},
    )


class FakeGmail:
    def __init__(self):
        self.address = ADDRESS
        self.scope = GRANTED
        self.drafts: dict[str, dict] = {}
        self.messages: list[dict] = []
        self.calls: list[str] = []
        self.forms: list[dict] = []
        self.revoked: list[str] = []
        #: "POST /drafts/send" -> what happens instead (a response), or
        #: ("before" | "after", what to raise around it). Used up once.
        self.next: dict[str, object] = {}
        self._made = 0

    # ── what a test looks at ────────────────────────────────────────────

    @property
    def sent(self) -> list:
        """The emails that went out, parsed."""
        return [message_from_bytes(m["mime"], policy=default) for m in self.messages if m["sent"]]

    def count(self, call: str) -> int:
        return self.calls.count(call)

    def receive(self, thread_id: str, message_id: str) -> None:
        """The client answers on a thread."""
        self.messages.append({
            "id": self._id("m"), "threadId": thread_id, "sent": False,
            "mime": f"Message-ID: {message_id}\r\n\r\nYes".encode(),
        })

    # ── the server ──────────────────────────────────────────────────────

    def _id(self, prefix: str) -> str:
        self._made += 1
        return f"{prefix}{self._made}"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/gmail/v1/users/me")
        parts = path.strip("/").split("/")
        named = parts[0] in ("drafts", "messages", "threads") and len(parts) > 1 and parts[1] != "send"
        call = f"{request.method} /{parts[0]}/{{id}}" if named else f"{request.method} {path}"
        self.calls.append(call)
        planned = self.next.pop(call, None)
        if isinstance(planned, httpx.Response):
            return planned
        when, trouble = planned if isinstance(planned, tuple) else (None, None)
        if when == "before":
            raise trouble
        response = self._answer(request, call, parts[-1])
        if when == "after":
            raise trouble
        return response

    def _answer(self, request: httpx.Request, call: str, last: str) -> httpx.Response:
        if call in ("POST /token", "POST /revoke"):
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.forms.append(form)
            if call == "POST /revoke":
                self.revoked.append(form["token"])
                return httpx.Response(200)
            return httpx.Response(200, json={
                "access_token": "access", "scope": self.scope,
                **({"refresh_token": "refresh"} if "code" in form else {}),
            })
        if request.headers.get("authorization") != "Bearer access":
            return refusal(401, "authError", "Invalid Credentials")
        if call == "GET /profile":
            return httpx.Response(200, json={"emailAddress": self.address})
        if call == "POST /drafts":
            message = json.loads(request.content)["message"]
            draft = {
                "id": self._id("d"), "mime": base64.urlsafe_b64decode(message["raw"]),
                "threadId": message.get("threadId") or self._id("t"),
            }
            self.drafts[draft["id"]] = draft
            return httpx.Response(200, json={"id": draft["id"]})
        if call == "POST /drafts/send":
            draft = self.drafts.pop(json.loads(request.content)["id"], None)
            if draft is None:
                return refusal(404, "notFound", "Requested entity was not found.")
            sent = {"id": self._id("m"), "threadId": draft["threadId"], "sent": True}
            sent["mime"] = f"Message-ID: <{sent['id']}@mail.example>\r\n".encode() + draft["mime"]
            self.messages.append(sent)
            return httpx.Response(200, json={"id": sent["id"], "threadId": sent["threadId"]})
        if call in ("GET /drafts/{id}", "DELETE /drafts/{id}"):
            if last not in self.drafts:
                return refusal(404, "notFound", "Requested entity was not found.")
            if request.method == "DELETE":
                del self.drafts[last]
                return httpx.Response(204)
            return httpx.Response(200, json={"id": last})
        if call == "GET /messages":
            newest = [m for m in reversed(self.messages) if m["sent"]]
            limit = int(request.url.params["maxResults"])
            return httpx.Response(200, json={"messages": [{"id": m["id"]} for m in newest[:limit]]})
        wanted = request.url.params.get("metadataHeaders", "")
        if call == "GET /messages/{id}":
            [found] = [m for m in self.messages if m["id"] == last]
            return httpx.Response(200, json=self._metadata(found, wanted))
        if call == "GET /threads/{id}":
            on = [self._metadata(m, wanted) for m in self.messages if m["threadId"] == last]
            if not on:
                return refusal(404, "notFound", "Requested entity was not found.")
            return httpx.Response(200, json={"id": last, "messages": on})
        raise AssertionError(f"unexpected call to Google: {call}")

    def _metadata(self, message: dict, header: str) -> dict:
        value = message_from_bytes(message["mime"], policy=default)[header]
        return {
            "id": message["id"], "threadId": message["threadId"],
            "labelIds": ["SENT" if message["sent"] else "INBOX"],
            "payload": {"headers": [{"name": header, "value": str(value)}] if value else []},
        }


@contextmanager
def connected_to(fake: FakeGmail):
    """A deployment set up for Gmail, whose every call to Google ends here."""
    with patch.object(gmail, "transport", httpx.MockTransport(fake)), \
            patch.object(settings, "google_client_id", "client"), \
            patch.object(settings, "google_client_secret", "client-secret"), \
            patch.object(settings, "token_key", Fernet.generate_key().decode()), \
            patch.object(settings, "web_url", "https://app.example/"):
        yield fake
