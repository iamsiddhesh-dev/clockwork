"""Who a request belongs to.

The web app signs people in with Supabase Auth (a magic link, or anonymous
sign-in for the demo) and sends the access token as
`Authorization: Bearer <token>`. This module checks the token's signature
against the project's published keys, then its audience, issuer and expiry.
Nothing here asks Supabase on each request: the keys are fetched once and
cached. See docs/adr/0006-supabase-sign-in.md.

The token's `sub` is the auth user's id, and that id is the workspace id:
`account.id`, which every other table calls `user_id`. The account row is
made by `POST /accounts` once sign-in completes, so a valid token alone does
not bring a deleted workspace back.

These take no token: `/health`, the public intake form
(`/intake/{account_id}`, which strangers post to), the opt-out link in an email
(`/stop/{account_id}/{letter_id}`) and `/internal/worker/drain`, which takes the
cron secret instead. The intake form's and the opt-out's queries run as the
workspace their link names, so row level security still confines them to that one.
"""

import logging
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
import jwt
from fastapi import Depends, Header, HTTPException
from starlette.concurrency import run_in_threadpool

from .config import settings
from .db import as_service, as_user, bind_user, connection, run_alone, transaction
from .repo import accounts

log = logging.getLogger(__name__)

#: Supabase signs access tokens with this audience for every signed-in
#: user, anonymous ones included.
AUDIENCE = "authenticated"
#: Algorithms accepted. Never `none`, never a shared-secret HS256: the keys
#: come from a public document, and a key from there must not double as an
#: HMAC secret.
ALGORITHMS = ["ES256", "RS256"]
#: Clock difference tolerated between Supabase and this server.
LEEWAY_SECONDS = 30
#: A token naming a key we do not have makes us fetch the keys again, at most
#: this often. Otherwise made-up key ids would each cost a fetch.
REFETCH_AFTER_SECONDS = 60.0
FETCH_TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True)
class Caller:
    user_id: str
    email: str | None
    anonymous: bool


class _Keys:
    """The project's signing keys, by key id, fetched when first needed."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._keys: dict[str, Any] = {}
        #: Never, at first. Not 0: monotonic() may count from boot, and 0 would
        #: then read as just now on a server that has only started.
        self._fetched_at: float | None = None
        self._fixed = False

    def use(self, jwks: dict) -> None:
        """Use these keys and never fetch. For tests."""
        with self._lock:
            self._keys = self._parse(jwks)
            self._fixed = True

    def reset(self) -> None:
        with self._lock:
            self._keys, self._fetched_at, self._fixed = {}, None, False

    def get(self, kid: str) -> Any:
        key = self._keys.get(kid)
        if key is not None or self._fixed:
            return key
        with self._lock:
            key = self._keys.get(kid)
            if key is None and (
                self._fetched_at is None
                or time.monotonic() - self._fetched_at >= REFETCH_AFTER_SECONDS
            ):
                self._keys = self._parse(self._fetch())
                self._fetched_at = time.monotonic()
                key = self._keys.get(kid)
        return key

    @staticmethod
    def _parse(jwks: dict) -> dict[str, Any]:
        keys = {}
        for entry in jwks.get("keys", []):
            if entry.get("kid") and entry.get("alg") in ALGORITHMS:
                keys[entry["kid"]] = jwt.PyJWK(entry).key
        return keys

    @staticmethod
    def _fetch() -> dict:
        try:
            res = httpx.get(_auth_url() + "/.well-known/jwks.json", timeout=FETCH_TIMEOUT_SECONDS)
            res.raise_for_status()
            return res.json()
        except httpx.HTTPError as exc:
            log.warning("could not fetch the signing keys: %r", exc)
            raise HTTPException(503, "Sign-in is unavailable right now") from exc


keys = _Keys()


def _auth_url() -> str:
    if not settings.supabase_url:
        raise HTTPException(503, "Sign-in is not configured")
    return settings.supabase_url.rstrip("/") + "/auth/v1"


def verify(token: str) -> Caller:
    """The caller a Supabase access token names, or 401."""
    refused = HTTPException(401, "Sign in again")
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise refused from exc
    if header.get("alg") not in ALGORITHMS:
        raise refused
    issuer = _auth_url()
    key = keys.get(str(header.get("kid", "")))
    if key is None:
        raise refused
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=ALGORITHMS,
            audience=AUDIENCE,
            issuer=issuer,
            leeway=LEEWAY_SECONDS,
            options={"require": ["exp", "sub", "aud", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise refused from exc
    if claims.get("role") != AUDIENCE or not _valid_uuid(claims["sub"]):
        raise refused
    return Caller(
        user_id=str(UUID(claims["sub"])),
        email=claims.get("email") or None,
        anonymous=bool(claims.get("is_anonymous")),
    )


def current_caller(authorization: str | None = Header(default=None)) -> Caller:
    """FastAPI dependency: a verified token, whether or not its workspace
    exists yet. Only the routes that make the workspace use this directly."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "Sign in first")
    return verify(token.strip())


async def get_current_user_id(caller: Caller = Depends(current_caller)) -> str:
    """FastAPI dependency for ordinary routes: the caller's workspace id.

    One statement, which also notes the visit. A workspace that does not
    exist (deleted, or never made) is a 401, so the web app signs out rather
    than showing empty screens.

    Then every database block for the rest of the request runs as this
    workspace (`db.bind_user`). Async on purpose: a sync dependency runs on a
    worker thread with a copy of the request's context, so a scope set there
    would never reach the route.
    """
    if not await run_in_threadpool(_visit, caller.user_id, caller.anonymous):
        raise HTTPException(401, "No workspace for this sign-in")
    bind_user(caller.user_id)
    return caller.user_id


def _visit(user_id: str, anonymous: bool) -> bool:
    return bool(run_alone(user_id, accounts.visit(user_id=user_id, anonymous=anonymous)))


def ensure_account(caller: Caller) -> bool:
    """Make the caller's workspace if it is not there. True if it was made."""
    with as_user(caller.user_id), connection() as conn:
        return accounts.create(conn, user_id=caller.user_id, anonymous=caller.anonymous)


def get_account(caller: Caller) -> dict:
    """The workspace row and who it belongs to -- what Settings shows."""
    with as_user(caller.user_id), connection() as conn:
        account = accounts.get(conn, user_id=caller.user_id)
    if not account:
        raise HTTPException(401, "No workspace for this sign-in")
    return account | {"email": caller.email, "anonymous": caller.anonymous}


def delete_account(user_id: str) -> None:
    """Really delete it, and the sign-in with it.

    Every user_id foreign key is ON DELETE CASCADE (see 006_accounts.sql), so
    deleting the account row takes the profile, threads, messages, deals,
    runs, events, approvals, tasks, ledger, settings, sources, opportunities,
    quotes and invoices with it. The auth user goes in the same transaction:
    "delete my account" that leaves the email signed up is not a delete.

    As the service: the workspace role may not touch auth.users. The id is
    the verified caller's own.
    """
    with as_service(), transaction() as conn:
        accounts.delete(conn, user_id=user_id)


def _valid_uuid(value: object) -> bool:
    try:
        UUID(str(value))
        return True
    except (ValueError, AttributeError, TypeError):
        return False


def is_owner(user_id: str) -> bool:
    """Whether this workspace belongs to whoever runs the deployment."""
    owner = (settings.owner_user_id or "").strip()
    return bool(owner) and owner.lower() == user_id.lower()


def owner_only(user_id: str = Depends(get_current_user_id)) -> str:
    """FastAPI dependency for what counts across workspaces. 404 and not 403:
    nobody else needs to know there is such a page."""
    if not is_owner(user_id):
        raise HTTPException(404, "Not Found")
    return user_id


async def intake_workspace(user_id: str) -> str:
    """FastAPI dependency for the public intake form: the workspace its link
    names, or 404. The rest of the request runs as that workspace, so what a
    stranger's message sets off stays inside it.

    The shape check runs first: a malformed id would otherwise reach postgres
    and come back as a 500 about invalid UUID syntax.
    """
    if not user_id or not _valid_uuid(user_id):
        raise HTTPException(404, "No such workspace")
    user_id = str(UUID(user_id))
    if not await run_in_threadpool(_exists, user_id):
        raise HTTPException(404, "No such workspace")
    bind_user(user_id)
    return user_id


def _exists(user_id: str) -> bool:
    with as_user(user_id), connection() as conn:
        return accounts.exists(conn, user_id=user_id)


def cron_authorized(authorization: str | None, secret: str | None) -> bool:
    """Whether a scheduler call carries the shared secret.

    `Authorization: Bearer <secret>` is the shape both Vercel Cron and a
    GitHub Actions curl send. No secret configured is always False: an
    endpoint that runs the agent across every workspace must never fall
    open just because a deployment forgot a variable. Compared in constant
    time so the response timing says nothing about how close a guess was.
    """
    if not secret:
        return False
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return False
    return secrets.compare_digest(token.strip().encode(), secret.encode())
