"""Connecting a freelancer's Gmail, and keeping the token that sends from it.

The browser goes to Google and comes back to the web app with a code, which
the web app posts here with the signed-in user's own token. `state` ties the
two halves together: it is encrypted, names the workspace that asked, holds
the PKCE verifier and lasts ten minutes. So a link somebody else started
cannot attach their mailbox to this workspace, or this one's to theirs, and
nothing has to be stored in between.

The refresh token is encrypted with `TOKEN_KEY` (Fernet) together with the
workspace it belongs to, so a row copied into another workspace does not
open there. The key is only in the api's environment: the database alone
sends nothing. See docs/adr/0014-gmail-send.md.
"""

import json
import logging
import secrets

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from . import gmail
from .config import settings
from .db import as_user, connection, transaction
from .repo import mailboxes
from .retry import TryLater

logger = logging.getLogger("clockwork.mailbox")

STATE_SECONDS = 600
CALLBACK_PATH = "/auth/gmail/callback"


class CannotConnect(Exception):
    """Why, fit to show a person."""


class PermissionMissing(CannotConnect):
    """They unticked something on Google's page."""


def available() -> bool:
    """Whether this deployment is set up for Gmail at all."""
    return all(
        (settings.google_client_id, settings.google_client_secret, settings.token_key, settings.web_url)
    )


def web_url() -> str:
    return (settings.web_url or "").rstrip("/")


def _redirect_uri() -> str:
    return web_url() + CALLBACK_PATH


# ── sealing ─────────────────────────────────────────────────────────────


def _box() -> MultiFernet:
    return MultiFernet([Fernet(k.strip()) for k in (settings.token_key or "").split(",") if k.strip()])


def _seal(purpose: str, user_id: str, value: str) -> str:
    return _box().encrypt(json.dumps([purpose, user_id, value]).encode()).decode()


def _unseal(purpose: str, user_id: str, sealed: str, *, ttl: int | None = None) -> str | None:
    """None if it was not sealed for this, for this workspace, or in time."""
    try:
        was_for, owner, value = json.loads(_box().decrypt(sealed.encode(), ttl=ttl))
    except (InvalidToken, ValueError):
        return None
    return value if (was_for, owner) == (purpose, user_id) else None


# ── connecting ──────────────────────────────────────────────────────────


def begin(user_id: str) -> str:
    """Google's consent page, for this workspace."""
    verifier = secrets.token_urlsafe(48)
    return gmail.consent_url(
        state=_seal("connect", user_id, verifier), verifier=verifier, redirect_uri=_redirect_uri()
    )


def finish(user_id: str, *, code: str, state: str) -> None:
    verifier = _unseal("connect", user_id, state, ttl=STATE_SECONDS)
    if verifier is None:
        raise CannotConnect("That sign-in took too long or was started elsewhere. Try again.")
    try:
        granted = gmail.exchange(code=code, verifier=verifier, redirect_uri=_redirect_uri())
        refresh_token = granted.get("refresh_token")
        # Google's page lets people untick a permission.
        missing = set(gmail.SCOPES) - set(str(granted.get("scope", "")).split())
        if missing or not refresh_token:
            _revoke_quietly(refresh_token or granted["access_token"])
            raise PermissionMissing("Clockwork needs both Gmail permissions. Try again and allow both.")
        email = gmail.Gmail(granted["access_token"]).address()
    except (gmail.GmailError, TryLater) as exc:
        logger.warning("could not connect a mailbox: %s", exc)
        raise CannotConnect("Google didn't complete the connection. Try again.") from exc
    with as_user(user_id), connection() as conn:
        mailboxes.save(
            conn, user_id=user_id, email=email, refresh_token=_seal("gmail", user_id, refresh_token)
        )


def disconnect(user_id: str) -> None:
    """Forget the token, then ask Google to void it. In that order: if Google
    does not answer, the mailbox is disconnected here all the same."""
    with as_user(user_id), transaction() as conn:
        sealed = mailboxes.grant(conn, user_id=user_id)
        mailboxes.remove(conn, user_id=user_id)
    revoke(user_id, sealed)


def sealed_grant(user_id: str) -> str | None:
    with as_user(user_id), connection() as conn:
        return mailboxes.grant(conn, user_id=user_id)


def revoke(user_id: str, sealed: str | None) -> None:
    token = _unseal("gmail", user_id, sealed) if sealed and settings.token_key else None
    if token:
        _revoke_quietly(token)


def _revoke_quietly(token: str) -> None:
    try:
        gmail.revoke(token)
    except (gmail.GmailError, TryLater) as exc:
        logger.warning("could not revoke a Gmail token: %s", exc)


# ── using it ────────────────────────────────────────────────────────────


def open_mailbox(user_id: str, sealed: str) -> gmail.Gmail:
    """Ready to use. `Lapsed` if the token no longer opens it, or was sealed
    with a key this deployment does not have."""
    token = _unseal("gmail", user_id, sealed) if settings.token_key else None
    if token is None:
        raise gmail.Lapsed()
    return gmail.Gmail.open(token)
