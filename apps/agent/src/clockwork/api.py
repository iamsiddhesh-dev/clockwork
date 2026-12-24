"""FastAPI app -- API + agent host.

Routes:
  GET   /runs                      -> list recent runs
  GET   /runs/{id}                 -> one run
  POST  /accounts                  -> create a workspace (onboarding step 1)
  POST  /demo                      -> fill an anonymous visitor's workspace
                                       with the demo's rows
  GET   /accounts/me               -> which workspace this is, and its email
  DELETE /accounts/me              -> delete the workspace and everything in it
  GET   /runs/{id}/events          -> SSE stream of agent_event rows
  GET   /threads                   -> list threads
  GET   /threads/{id}              -> thread + messages + its deal
  PATCH /threads/{id}              -> set the contact's email address
  POST  /threads/{id}/read         -> read up to this message
  POST  /threads/{id}/messages     -> log a client's reply, 202 + a run
  GET   /search?q=                 -> one ranked list across every entity
  GET   /today                     -> what needs you, and what comes next
  GET   /summary                   -> what the frame shows: counts, the
                                       clock's marks, whose workspace it is
  GET   /clients                   -> everyone, and where each one stands
  GET   /clients/{id}              -> a client's page
  GET   /money                     -> what was quoted and what is owed
  GET   /activity                  -> what the agent did, newest first
  GET   /activity/{id}             -> one run, and who it was about
  GET   /deals                     -> list deals (pipeline table)
  POST  /deals/{id}/quote          -> 202 + a run: price the deal
  GET   /quotes                    -> list quotes
  POST  /quotes/{id}/accepted      -> human records the client said yes
  POST  /quotes/{id}/declined      -> human records the client said no
  POST  /quotes/{id}/invoice       -> raise an invoice for an accepted quote
  GET   /invoices                  -> list invoices
  POST  /invoices/{id}/paid        -> human records payment received
  POST  /invoices/{id}/paid/undo   -> it was marked paid by mistake
  POST  /invoices/{id}/chase       -> 202 + a run: draft the next reminder
  GET   /approvals?status=pending  -> list approvals
  GET   /approvals/{id}            -> one letter, with what was said before it
  PATCH /approvals/{id}            -> edit a pending approval's payload
  POST  /approvals/{id}/approve    -> 202 + a run: held 10 s, then carried
                                       out and delivered
  POST  /approvals/{id}/undo       -> take back a held yes, or a no
  POST  /approvals/{id}/reject     -> reject: nothing is sent, its draft closes
  GET   /intake/{id}               -> public: who this intake link reaches
  POST  /intake/{id}               -> public, no auth, limited -- creates
                                       thread + message, 202 + a run
  POST  /threads/{id}/not-spam     -> answer a message held as spam, 202 + a run
  GET   /mailbox                   -> the Gmail account letters go out from
  POST  /mailbox/connect           -> Google's consent page to send the
                                       browser to
  POST  /mailbox/callback          -> finish: the code Google sent back
  POST  /mailbox/check             -> look for replies now
  DELETE /mailbox                  -> disconnect it
  GET   /suppressions              -> who is not to get email
  POST  /suppressions              -> add an address
  DELETE /suppressions/{id}        -> take one off
  GET   /stop/{id}/{letter}        -> public: whose letter an opt-out link is in
  POST  /stop/{id}/{letter}        -> public: its reader wants no more email
  GET   /profile                   -> the freelancer's profile
  PUT   /profile                   -> create or replace it
  PATCH /profile                   -> save only what was sent
  POST  /profile/import            -> 202 + a run: read GitHub and a site
  GET   /sources                   -> the job boards
  GET   /opportunities             -> leads, best fit first
  GET   /opportunities/stats       -> totals for the whole workspace
  GET   /opportunities/{id}        -> one lead, and its pitch if there is one
  POST  /opportunities/{id}/dismiss -> set a lead aside
  POST  /opportunities/{id}/restore -> bring it back
  POST  /opportunities/sync        -> 202 + a run: fetch the job boards
  POST  /opportunities/verify      -> 202 + a run: check the links
  POST  /opportunities/score       -> 202 + a run: score leads for fit
  POST  /opportunities/{id}/pitch  -> 202 + a run: draft a pitch
  GET   /clock                     -> current virtual time
  POST  /clock/advance             -> demo control: fast-forward + drain
                                       any tasks that become due
  POST  /clock/reset               -> demo control: back to real time
  GET   /jobs?status=dead          -> jobs that gave up (the dead letter list)
  POST  /jobs/{id}/retry           -> send a dead job back to the queue
  POST  /internal/worker/drain     -> run queued jobs and due tasks (Bearer
                                       CRON_SECRET; pg_cron calls it)
  GET   /ops                       -> the owner's numbers across workspaces
  GET   /health

An approved message goes out from the freelancer's Gmail if they connected
one and the conversation has an address; otherwise it is recorded as sent and
they send it themselves (see delivery.py). With Gmail connected, answers to
those letters are read from it (see inbox.py). Any other client's words come in
through POST /threads/{id}/messages or the public intake form.

No route waits for a model or anyone else's server. One that needs either
answers `202` with a run (`run_id`) that a job is carrying on: follow it on
GET /runs/{id}/events, which ends with the finished run. Its `outcome` says
what came of it, and a step's `payload.result` holds what a screen shows.
The exceptions are /clock/advance, the demo's fast-forward, which runs the
jobs it makes due before it answers, and connecting or disconnecting Gmail,
which asks Google a quick question or two while the browser is between pages.

The routes that take `once` are one transaction each and accept an
`Idempotency-Key` header: the same request sent again with the same key
gets the first answer back instead of doing it twice (see idempotency.py).

Lists are paginated: `?limit=&offset=`, with the unfiltered total in
an `X-Total-Count` response header rather than wrapped around the body,
so the shape a caller parses does not change with the feature.

Identity: a route takes a Supabase access token as `Authorization: Bearer`, and
the token's workspace must exist (see auth.py). POST /accounts and POST /demo,
which make the workspace, need only the token. /intake, /stop and /health need
none, and /internal/worker/drain takes the scheduler secret instead. Every route that touches one specific resource (a
thread, an approval, a run) also checks that resource's own user_id
matches the caller, so knowing one id never leaks another workspace.

Background work runs as jobs (worker.py), not in this process: locally
`python -m clockwork.worker` drains them as they are queued; on Vercel, where
no process outlives a request, pg_cron calls `POST /internal/worker/drain`.
"""

import asyncio
import hashlib
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Callable, Literal
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import clients as client_book
from . import clock, decisions, demo, letters, logs, mailbox, ops, payments, worker
from . import intake as intake_guard
from .auth import (
    Caller,
    cron_authorized,
    current_caller,
    delete_account,
    ensure_account,
    get_account,
    get_current_user_id,
    intake_workspace,
    is_owner,
    owner_only,
)
from .clock import now as clock_now
from .config import parse_origins, settings
from .context import run_context
from .db import Conn, as_user, close_pool, connection, transaction
from .demo_limit import room_for_demo
from .idempotency import REPLAYED, Once, once
from .overview import summary as build_summary
from .repo import (
    NotFound,
    accounts,
    approvals,
    deals,
    invoices,
    jobs,
    lists,
    mailboxes,
    opportunities,
    outbox,
    profiles,
    quotes,
    suppressions,
    tasks,
    threads,
)
from .repo import runs as run_repo
from .repo import today as today_repo
from .runs import (
    queue_conversation_run,
    queue_intake_run,
    queue_run,
    record_failure,
    record_step,
    reply_prompt,
)
from .search import search as run_search
from .sources import ensure_sources
from .today import today as build_today
from .tools.approvals import Refused
from .tools.money import check_quotable, raise_invoice
from .tools.pitching import check_pitchable
from .tools.sourcing import ProfileMissingError, left_to_score, require_profile


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        yield
    finally:
        close_pool()


app = FastAPI(title="Clockwork Agent API", lifespan=lifespan)

# Which browser origins may call this API. Read from ALLOWED_ORIGINS so the
# same code serves the local dev server and the deployed frontend; see
# config.py for the defaults.
# Added first so it runs inside CORS: the form's page must be able to read a 413.
app.add_middleware(intake_guard.BodyLimit)
app.add_middleware(
    CORSMiddleware,
    allow_origins=parse_origins(settings.allowed_origins),
    allow_origin_regex=settings.allowed_origin_regex or None,
    allow_methods=["*"],
    allow_headers=["*"],
    # Without this the browser hands the frontend a response whose
    # X-Total-Count it is not allowed to read -- pagination would then
    # silently believe every list is one page long.
    expose_headers=["X-Total-Count", REPLAYED],
    # Every call from a page carries a token, so the browser asks first with
    # an OPTIONS request and by default remembers the answer for 5 seconds:
    # about two requests for every poll. 7200 is the longest Chrome keeps it.
    max_age=7200,
)
# Added last so it is outermost: every request gets an id and a line, the
# refused ones too.
app.add_middleware(logs.RequestLog)


@app.exception_handler(RequestValidationError)
async def refuse_a_malformed_request(_: Request, exc: RequestValidationError) -> JSONResponse:
    """What is wrong and where, without FastAPI's copy of what was sent: that
    can be a NaN, which JSON cannot carry back."""
    detail = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
    return JSONResponse({"detail": detail}, 422)


@app.exception_handler(psycopg.DataError)
async def refuse_what_postgres_cannot_hold(_: Request, exc: psycopg.DataError) -> JSONResponse:
    """An id that is not one is nobody's, so it is not found. A character text
    cannot hold, or a number too large, was the caller's too. Anything else of
    this kind is ours, and stays a 500."""
    if isinstance(exc, psycopg.errors.InvalidTextRepresentation) and "type uuid" in str(exc):
        return JSONResponse({"detail": "Not found"}, 404)
    # The driver refuses a NUL itself, with no code from postgres.
    if exc.sqlstate is None or isinstance(
        exc, (psycopg.errors.UntranslatableCharacter, psycopg.errors.NumericValueOutOfRange)
    ):
        return JSONResponse({"detail": "That has something in it that can't be saved"}, 422)
    raise exc


# ── pagination ──────────────────────────────────────────────────────────
#
# One page size cap for every list. The total goes in a header rather
# than changing `list[dict]` into `{"items": [...], "total": n}`: the body
# stays exactly what it always was, so nothing that already reads these
# routes breaks, and a caller that does not care about paging can keep
# ignoring it.

PAGE_MAX = 200


#: On a route that leads to a model call (demo_limit.py).
DEMO = [Depends(room_for_demo)]


def page_window(limit: int, offset: int) -> tuple[int, int]:
    """Clamp what the query string asked for.

    A negative offset is an error to postgres, and an unbounded limit turns
    one careless URL into a full table sent over the wire.
    """
    return max(1, min(int(limit), PAGE_MAX)), max(0, int(offset))


def paginate(
    fetch: Callable[..., tuple[list[dict], int]],
    response: Response,
    limit: int,
    offset: int,
    **kw: Any,
) -> list[dict]:
    """Read one page with a repo function and publish the full total."""
    limit, offset = page_window(limit, offset)
    with connection() as conn:
        rows, total = fetch(conn, limit=limit, offset=offset, **kw)
    response.headers["X-Total-Count"] = str(total)
    return rows


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# ── background work ─────────────────────────────────────────────────────


def _queued(
    conn: Conn,
    *,
    user_id: str,
    kind: str,
    label: str,
    trigger_ref: str | None = None,
    payload: dict[str, Any] | None = None,
) -> dict:
    """The run of the job doing this, queued now unless one is already under
    way. Hold a lock on what it is about first, or two clicks queue one each."""
    run_id = jobs.run_in_progress(
        conn, user_id=user_id, kind=kind, trigger_ref=trigger_ref
    ) or queue_run(
        conn, user_id=user_id, kind=kind, label=label,
        trigger_ref=trigger_ref, payload=payload or {},
    )
    return {"run_id": run_id}


# ── workspace ───────────────────────────────────────────────────────────


@app.post("/accounts")
def post_account(caller: Caller = Depends(current_caller)) -> dict:
    """Make the signed-in caller's workspace. The web app calls this once
    sign-in completes; calling it again changes nothing."""
    created = ensure_account(caller)
    return {"account_id": caller.user_id, "created": created}


@app.get("/accounts/me")
def get_me(
    caller: Caller = Depends(current_caller), user_id: str = Depends(get_current_user_id)
) -> dict:
    """Which workspace this is, and the email it signs in with (none for
    the anonymous demo)."""
    return get_account(caller)


@app.post("/demo")
def post_demo(caller: Caller = Depends(current_caller)) -> dict:
    """Fill an anonymous visitor's new workspace with the demo freelancer.

    Only for an anonymous sign-in, so a real workspace never gets fictional
    clients mixed into it, and only once: a workspace with a profile is left
    as it is. The lock on the account row makes two clicks at once seed once.
    """
    if not caller.anonymous:
        raise HTTPException(403, "The demo is only for the anonymous sign-in")
    ensure_account(caller)
    with as_user(caller.user_id), transaction() as conn:
        accounts.lock(conn, user_id=caller.user_id)
        if profiles.get(conn, user_id=caller.user_id):
            return {"account_id": caller.user_id, "seeded": False}
        demo.seed(conn, caller.user_id)
    return {"account_id": caller.user_id, "seeded": True}


@app.delete("/accounts/me")
def delete_me(user_id: str = Depends(get_current_user_id)) -> dict:
    """Delete the workspace and everything in it. Cascades -- see
    auth.delete_account. There is no undo and none is implied."""
    grant = mailbox.sealed_grant(user_id)
    delete_account(user_id)
    mailbox.revoke(user_id, grant)
    return {"deleted": True}


# ── runs ────────────────────────────────────────────────────────────────


@app.get("/runs")
def list_runs(
    response: Response,
    limit: int = 30,
    offset: int = 0,
    user_id: str = Depends(get_current_user_id),
) -> list[dict]:
    return paginate(run_repo.newest_first, response, limit, offset, user_id=user_id)


@app.get("/runs/{run_id}")
def get_run(run_id: str, user_id: str = Depends(get_current_user_id)) -> dict:
    with connection() as conn:
        run = run_repo.get(conn, run_id, user_id=user_id)
    if not run:
        raise HTTPException(404, "run not found")
    return run


#: How long one event stream stays open. The client opens another if the run
#: is still going, so a serverless instance is never held for long.
STREAM_SECONDS = 50.0
#: Seconds between polls: quick at first, since a click usually finishes at
#: once, then once a second.
STREAM_POLL_FAST, STREAM_POLL_SLOW, STREAM_FAST_FOR = 0.25, 1.0, 3.0


@app.get("/runs/{run_id}/events")
async def stream_run_events(run_id: str, user_id: str = Depends(get_current_user_id)):
    """SSE stream of agent_event rows for a run, polling Postgres (no
    Supabase Realtime dependency -- swap for a Realtime subscription
    if polling latency ever becomes visible). The web app reads it with
    fetch rather than EventSource, so the token travels in the header and
    never in the url.

    Ends with an `event: run` carrying the run itself once it is finished. A
    stream that ends without one ran out of time with the run still going."""
    def read() -> tuple[list[dict], dict | None]:
        # A connection per poll, never held while sleeping.
        with connection() as conn:
            return (
                run_repo.events(conn, run_id, user_id=user_id),
                run_repo.get(conn, run_id, user_id=user_id),
            )

    if (await asyncio.to_thread(read))[1] is None:
        raise HTTPException(404, "run not found")

    async def event_stream():
        seen_ids: set[str] = set()
        started = time.monotonic()
        while (open_for := time.monotonic() - started) < STREAM_SECONDS:
            rows, run = await asyncio.to_thread(read)
            for row in rows:
                if row["id"] not in seen_ids:
                    seen_ids.add(row["id"])
                    yield f"data: {json.dumps(row, default=str)}\n\n"
            if run is None:
                return
            if run["status"] != "running":
                # One more look: the events and the run are read a moment
                # apart, so the last event may have landed in between.
                for row in (await asyncio.to_thread(read))[0]:
                    if row["id"] not in seen_ids:
                        yield f"data: {json.dumps(row, default=str)}\n\n"
                yield f"event: run\ndata: {json.dumps(run, default=str)}\n\n"
                return
            await asyncio.sleep(STREAM_POLL_FAST if open_for < STREAM_FAST_FOR else STREAM_POLL_SLOW)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# ── threads ─────────────────────────────────────────────────────────────


@app.get("/threads")
def list_threads(
    response: Response,
    limit: int = 25,
    offset: int = 0,
    user_id: str = Depends(get_current_user_id),
) -> list[dict]:
    return paginate(threads.latest_first, response, limit, offset, user_id=user_id)


@app.get("/threads/{thread_id}")
def get_thread_detail(thread_id: str, user_id: str = Depends(get_current_user_id)) -> dict:
    with connection() as conn:
        thread = threads.get(conn, thread_id, user_id=user_id)
        if not thread:
            raise HTTPException(404, "thread not found")
        return {
            "thread": thread,
            "messages": threads.messages(conn, thread_id, user_id=user_id),
            "deal": deals.on_thread(conn, thread_id, user_id=user_id),
        }


class ReadBody(BaseModel):
    #: The last message on the page. One that arrived since stays unread.
    message_id: UUID


@app.post("/threads/{thread_id}/read", status_code=204)
def read_thread(
    thread_id: str, req: ReadBody, user_id: str = Depends(get_current_user_id)
) -> None:
    """The conversation was opened. Safe to repeat."""
    with connection() as conn:
        threads.mark_read(conn, thread_id, user_id=user_id, message_id=str(req.message_id))


class ContactBody(BaseModel):
    contact_email: str | None


def _address(raw: str | None) -> str:
    address = letters.clean_address(raw)
    if address is None:
        raise HTTPException(422, "That isn't an email address")
    return address


@app.patch("/threads/{thread_id}")
def edit_thread(
    thread_id: str,
    req: ContactBody,
    once: Once = Depends(once),
    user_id: str = Depends(get_current_user_id),
) -> Response:
    """Who to write to. A pitched client has no address until they answer."""
    email = _address(req.contact_email) if (req.contact_email or "").strip() else None

    def act(conn: Conn) -> dict:
        try:
            return threads.set_contact_email(conn, thread_id, user_id=user_id, email=email)
        except NotFound as exc:
            raise HTTPException(404, "thread not found") from exc

    return once.do(act)


# ── gmail ───────────────────────────────────────────────────────────────


@app.get("/mailbox")
def get_mailbox(user_id: str = Depends(get_current_user_id)) -> dict:
    """`available` is whether this deployment can connect one at all."""
    with connection() as conn:
        return {"available": mailbox.available(), "mailbox": mailboxes.get(conn, user_id=user_id)}


def _can_connect(caller: Caller = Depends(current_caller)) -> None:
    if not mailbox.available():
        raise HTTPException(503, "Gmail is not set up on this deployment")
    if caller.anonymous:
        raise HTTPException(403, "The demo can't send email. Sign in with your email first.")


@app.post("/mailbox/connect", dependencies=[Depends(_can_connect)])
def connect_mailbox(user_id: str = Depends(get_current_user_id)) -> dict:
    return {"url": mailbox.begin(user_id)}


class GoogleCallback(BaseModel):
    code: str = Field(max_length=2000)
    state: str = Field(max_length=2000)


@app.post("/mailbox/callback", dependencies=[Depends(_can_connect)])
def finish_mailbox(req: GoogleCallback, user_id: str = Depends(get_current_user_id)) -> dict:
    try:
        mailbox.finish(user_id, code=req.code, state=req.state)
    except mailbox.CannotConnect as exc:
        status = 403 if isinstance(exc, mailbox.PermissionMissing) else 400
        raise HTTPException(status, str(exc)) from exc
    return get_mailbox(user_id)


@app.post("/mailbox/check", status_code=202, dependencies=[Depends(_can_connect)])
def check_mailbox(user_id: str = Depends(get_current_user_id)) -> dict:
    """Look for replies now, not at the next few minutes' check (inbox.py).
    Answers with a run to follow, whose outcome says how many came. A check
    already waiting its turn becomes this one: were it to go first, it would
    take the replies and this would find nothing."""
    with transaction() as conn:
        box = mailboxes.lock(conn, user_id=user_id)
        if box is None:
            raise HTTPException(409, "Gmail isn't connected.")
        if box["status"] != "connected":
            raise HTTPException(409, "Gmail needs reconnecting. You can do that in Settings.")
        jobs.call_off_waiting(conn, user_id=user_id, kind="check_mail")
        mailboxes.check_queued(conn, user_id=user_id)
        return _queued(conn, user_id=user_id, kind="check_mail", label="Check for replies")


@app.delete("/mailbox")
def disconnect_mailbox(user_id: str = Depends(get_current_user_id)) -> dict:
    mailbox.disconnect(user_id)
    return get_mailbox(user_id)


@app.get("/suppressions")
def list_suppressions(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    with connection() as conn:
        return suppressions.newest_first(conn, user_id=user_id)


class SuppressionBody(BaseModel):
    email: str
    #: `opt_out` is for undoing the removal of someone who asked for it.
    reason: Literal["manual", "opt_out"] = "manual"


@app.post("/suppressions")
def add_suppression(
    req: SuppressionBody, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    email = _address(req.email)

    def act(conn: Conn) -> dict:
        suppressions.add(conn, user_id=user_id, email=email, reason=req.reason)
        return {"email": email.lower()}

    return once.do(act)


@app.delete("/suppressions/{suppression_id}")
def remove_suppression(
    suppression_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    def act(conn: Conn) -> dict:
        if not suppressions.remove(conn, suppression_id, user_id=user_id):
            raise HTTPException(404, "no such address on the list")
        return {"removed": True}

    return once.do(act)


# The opt-out link in every letter. Its reader has no sign-in, and the letter's
# random id is the proof that they got it. Two steps, because mail scanners
# open every link in a message: only the button on the page counts.


def _opted_out_address(conn: Conn, user_id: str, letter_id: str) -> str:
    email = outbox.recipient(conn, letter_id, user_id=user_id)
    if email is None:
        raise HTTPException(404, "This link doesn't lead anywhere")
    return email


@app.get("/stop/{user_id}/{letter_id}")
def opt_out_details(letter_id: str, user_id: str = Depends(intake_workspace)) -> dict:
    with connection() as conn:
        email = _opted_out_address(conn, user_id, letter_id)
        card = profiles.public_card(conn, user_id=user_id)
        return {
            "name": card["name"] if card else None,
            "email": email,
            "stopped": suppressions.includes(conn, user_id=user_id, email=email),
        }


@app.post("/stop/{user_id}/{letter_id}")
def opt_out(letter_id: str, user_id: str = Depends(intake_workspace)) -> dict:
    with transaction() as conn:
        email = _opted_out_address(conn, user_id, letter_id)
        suppressions.add(conn, user_id=user_id, email=email, reason="opt_out")
    return {"email": email, "stopped": True}


# ── profile ─────────────────────────────────────────────────────────────
#
# Load-bearing, not settings-page filler: `recall` grounds every drafted
# reply in this, and score_fit ranks sourced opportunities against it. An
# empty profile means the agent has no voice to imitate and nothing to
# measure a lead against.


class ProfileBody(BaseModel):
    name: str
    title: str | None = None
    email: str | None = None
    skills: list[str] = []
    years_experience: int | None = None
    min_project_budget: float | None = None
    availability_hours: int | None = None
    rates: dict[str, Any] = {}
    positioning: str | None = None
    voice_samples: list[str] = []
    portfolio: list[dict[str, Any]] = []
    payment_terms: str | None = None
    timezone: str | None = None
    links: dict[str, Any] = {}


#: A field that was not sent. Not a value it may have: sending null is refused.
_NOT_SENT: Any = None


class ProfilePatch(BaseModel):
    """Some of a profile: the settings page saves a field as it is left. What
    is not sent is not touched, and inside `rates` and `links` neither is a key
    that is not sent. A value the column cannot hold is refused here."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(_NOT_SENT, min_length=1, pattern=r"\S")
    title: str | None = None
    email: str | None = None
    skills: list[str] = _NOT_SENT
    years_experience: int | None = Field(None, ge=0, le=60)
    min_project_budget: float | None = Field(None, ge=0)
    availability_hours: int | None = Field(None, ge=1, le=168)
    rates: dict[str, Any] = _NOT_SENT
    positioning: str | None = None
    portfolio: list[dict[str, Any]] = _NOT_SENT
    timezone: str | None = None
    links: dict[str, Any] = _NOT_SENT

    @field_validator("rates")
    @classmethod
    def a_rate_is_above_zero(cls, rates: dict[str, Any]) -> dict[str, Any]:
        hourly = rates.get("hourly")
        if "hourly" in rates and not (isinstance(hourly, (int, float)) and hourly > 0):
            raise ValueError("the hourly rate is a number above zero")
        return rates


class ImportRequest(BaseModel):
    github: str | None = None
    website: str | None = None
    linkedin: str | None = None
    resume_text: str | None = None


@app.post("/profile/import", status_code=202, dependencies=DEMO)
def post_profile_import(
    req: ImportRequest, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Read a GitHub account, a portfolio site and a pasted CV into a
    profile suggestion. Saves nothing: the run's last step holds it
    (`payload.result`), and the caller shows it back for confirmation. See
    importer.py for what is and is not actually fetchable."""
    inputs = req.model_dump()
    # The same links asked for again while being read follow the same run;
    # different ones are a different read.
    asked = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()

    def act(conn: Conn) -> dict:
        accounts.lock(conn, user_id=user_id)
        return _queued(
            conn, user_id=user_id, kind="import_profile", label="Read GitHub and portfolio",
            trigger_ref=asked, payload={"inputs": inputs},
        )

    return once.do(act, status_code=202)


@app.get("/profile")
def get_profile(user_id: str = Depends(get_current_user_id)) -> dict | None:
    with connection() as conn:
        return profiles.get(conn, user_id=user_id)


@app.put("/profile")
def put_profile(
    body: ProfileBody, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Create or update the caller's profile. Upsert rather than separate
    POST/PUT -- there is exactly one profile per user, and the caller
    shouldn't have to know whether it exists yet."""
    return once.do(lambda conn: profiles.save(conn, user_id=user_id, fields=body.model_dump()))


@app.patch("/profile")
def patch_profile(
    body: ProfilePatch, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Save only what was sent. Two fields saved at the same moment, from one
    screen or two, cannot put each other back."""
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(422, "Nothing to save")

    def act(conn: Conn) -> dict:
        # Or two first saves would each find no row and make one.
        accounts.lock(conn, user_id=user_id)
        if "name" not in fields and profiles.get(conn, user_id=user_id) is None:
            raise HTTPException(409, "Add your name first")
        return profiles.save(conn, user_id=user_id, fields=fields, merge=True)

    return once.do(act)


# ── opportunities (outbound sourcing) ───────────────────────────────────

@app.get("/opportunities")
def list_opportunities(
    response: Response,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
    include_dismissed: bool = False,
    user_id: str = Depends(get_current_user_id),
) -> list[dict]:
    """Best fit first. Unscored rows sort last rather than being hidden --
    "not scored yet" is a real state the screen needs to show.

    Dismissed rows are excluded here rather than filtered out by the
    caller. Filtering after paging is how a page of twenty arrives
    holding fourteen, and how a total of eighty-four describes a list
    nobody can page to the end of.

    The sort has `id` on the end for a reason: two postings with the same
    fit score and no posted_at are otherwise in whatever order Postgres
    felt like, which is free to differ between the query for page one and
    the query for page two -- so a row can appear twice and another never
    appear at all.
    """
    # The deal's thread rides along, so a posting that became a real
    # conversation can link straight to it instead of showing a dead
    # "Draft a pitch" button.
    return paginate(
        opportunities.best_first,
        response,
        limit,
        offset,
        user_id=user_id,
        status=status,
        include_dismissed=include_dismissed,
    )


@app.get("/opportunities/stats")
def opportunity_stats(user_id: str = Depends(get_current_user_id)) -> dict:
    """Totals for the whole workspace, not for whichever page is on
    screen.

    The list is paged, so counting the rows in hand would turn "84 sourced,
    61 scored" into "20 sourced, 14 scored" -- a number that shrinks as you paginate
    is worse than no number. These are counted over everything, and
    `to_score` is what the score button has left to do.
    """
    with connection() as conn:
        sources = ensure_sources(user_id, conn)
        counted = opportunities.counts_by_source(conn, user_id=user_id)
        to_score = left_to_score(conn, user_id)
        worth = opportunities.worth_a_pitch(conn, user_id=user_id)
    by_source = {row["source_id"]: row["total"] for row in counted}

    return {
        "total": sum(row["total"] for row in counted),
        "scored": sum(row["scored"] for row in counted),
        "to_score": to_score,
        "worth": worth,
        "by_source": {source["id"]: by_source.get(source["id"], 0) for source in sources},
    }


@app.get("/sources")
def list_sources(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    return ensure_sources(user_id)


def _for_workspace(
    once: Once, user_id: str, *, kind: str, label: str, payload: dict | None = None,
    check: Callable[[Conn], Any] = lambda conn: None,
) -> Response:
    """Queue work on the workspace as a whole. While a job of this kind is
    under way, asking again answers with its run."""
    def act(conn: Conn) -> dict:
        accounts.lock(conn, user_id=user_id)
        check(conn)
        return _queued(conn, user_id=user_id, kind=kind, label=label, payload=payload)

    return once.do(act, status_code=202)


@app.post("/opportunities/sync", status_code=202)
def sync_opportunities(
    once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Pull every enabled feed and cache the results. The run's result says
    what each source returned, so a feed that errored is visible rather than
    silently looking like 'no new leads'."""
    return _for_workspace(once, user_id, kind="sync_sources", label="Find leads")


class ScoreRequest(BaseModel):
    limit: int = Field(10, ge=1, le=50)


@app.post("/opportunities/score", status_code=202, dependencies=DEMO)
def score_opportunities(
    req: ScoreRequest, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Score a batch of unscored opportunities against the caller's profile.
    Batched on purpose: see requested.score_opportunities."""
    def has_profile(conn: Conn) -> None:
        try:
            require_profile(conn, user_id)
        except ProfileMissingError as exc:
            raise HTTPException(400, str(exc)) from exc

    return _for_workspace(
        once, user_id, kind="score_opportunities", label="Score opportunities",
        payload={"limit": req.limit}, check=has_profile,
    )


class VerifyRequest(BaseModel):
    limit: int = Field(40, ge=1, le=100)
    force: bool = False


@app.post("/opportunities/verify", status_code=202)
def verify_links(
    req: VerifyRequest, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Check that each sourced posting still resolves and is still open.

    Results are stored, not recomputed per page load -- a check is a
    round trip to someone else's server. See sources/verify.py for why
    this is plain HTTP and not a headless browser.
    """
    return _for_workspace(
        once, user_id, kind="verify_links", label="Check links",
        payload={"limit": req.limit, "force": req.force},
    )


@app.post("/opportunities/{opportunity_id}/pitch", status_code=202, dependencies=DEMO)
def pitch_opportunity(
    opportunity_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Draft outbound outreach for one opportunity. Queues an approval --
    nothing is sent here."""
    def act(conn: Conn) -> dict:
        try:
            # Locked, so of two clicks at once the second sees the first's job.
            opportunity = opportunities.lock(conn, opportunity_id, user_id=user_id)
            check_pitchable(opportunity, profiles.get(conn, user_id=user_id))
        except NotFound as exc:
            raise HTTPException(404, "opportunity not found") from exc
        except Refused as exc:
            raise HTTPException(400, str(exc)) from exc
        return _queued(
            conn, user_id=user_id, kind="draft_pitch", label="Draft a pitch",
            trigger_ref=opportunity_id, payload={"opportunity_id": opportunity_id},
        )

    return once.do(act, status_code=202)


@app.get("/opportunities/{opportunity_id}")
def get_opportunity(opportunity_id: str, user_id: str = Depends(get_current_user_id)) -> dict:
    """One posting, and the pitch for it that is waiting or on its way."""
    with connection() as conn:
        found = opportunities.with_deal(conn, opportunity_id, user_id=user_id)
        if not found:
            raise HTTPException(404, "opportunity not found")
        pitch = approvals.standing_pitch(conn, user_id=user_id, opportunity_id=opportunity_id)
        letter = None
        if pitch and pitch["status"] != "executed":
            letter = _letter(conn, approvals.card(conn, pitch["id"], user_id=user_id), user_id)
        return {"opportunity": found, "letter": letter}


@app.post("/opportunities/{opportunity_id}/restore")
def restore_opportunity(
    opportunity_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Take back a dismissal. Asked of one that was not dismissed, it says so
    by changing nothing."""
    try:
        return once.do(lambda conn: opportunities.restore(conn, opportunity_id, user_id=user_id))
    except NotFound as exc:
        raise HTTPException(404, "opportunity not found") from exc


@app.post("/opportunities/{opportunity_id}/dismiss")
def dismiss_opportunity(
    opportunity_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    try:
        return once.do(lambda conn: opportunities.dismiss(conn, opportunity_id, user_id=user_id))
    except NotFound as exc:
        raise HTTPException(404, "opportunity not found") from exc


# ── search ──────────────────────────────────────────────────────────────


@app.get("/search")
def get_search(q: str = "", user_id: str = Depends(get_current_user_id)) -> dict:
    """Search postings, conversations, deals, invoices and runs at once.

    One endpoint rather than per-screen filtering, because the header box
    promises to search everything and a promise the UI cannot keep is
    worse than no box at all. See search.py.
    """
    return run_search(user_id, q)


# ── dashboard ───────────────────────────────────────────────────────────


@app.get("/summary")
def get_summary(
    caller: Caller = Depends(current_caller), user_id: str = Depends(get_current_user_id)
) -> dict:
    """What the app's frame shows on every page: counts, spend and the marks
    on the clock. `owner`: whether to offer the ops page. `demo`: whether to
    offer moving the clock."""
    return build_summary(user_id) | {"owner": is_owner(user_id), "demo": caller.anonymous}


@app.get("/today")
def get_today(user_id: str = Depends(get_current_user_id)) -> dict:
    """What needs the freelancer, what is happening, and what is next."""
    return build_today(user_id)


# ── deals ───────────────────────────────────────────────────────────────


@app.get("/deals")
def list_deals(
    response: Response,
    limit: int = 200,
    offset: int = 0,
    user_id: str = Depends(get_current_user_id),
) -> list[dict]:
    """Defaults to a wide page on purpose. The Money screen works out
    which deals are still quotable by comparing every deal against every
    live quote, and a half-read list there would offer to quote something
    already quoted. The pipeline screen asks for a real page size."""
    return paginate(deals.recently_updated, response, limit, offset, user_id=user_id)


@app.post("/deals/{deal_id}/quote", status_code=202, dependencies=DEMO)
def quote_deal(
    deal_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Price one deal. Queues a send_quote approval -- nothing is sent."""
    def act(conn: Conn) -> dict:
        try:
            deals.lock(conn, deal_id, user_id=user_id)
            check_quotable(conn, deal_id, user_id)
        except NotFound as exc:
            raise HTTPException(404, "deal not found") from exc
        except Refused as exc:
            raise HTTPException(400, str(exc)) from exc
        return _queued(
            conn, user_id=user_id, kind="draft_quote", label="Draft a quote",
            trigger_ref=deal_id, payload={"deal_id": deal_id},
        )

    return once.do(act, status_code=202)


# ── money ───────────────────────────────────────────────────────────────
#
# The four routes that record what the *client* did (accepted, declined,
# paid) are deliberately human-only -- there is no tool for them and the
# agent cannot call them. Inferring "they accepted" from an enthusiastic
# email is exactly the kind of guess that ends with a stranger being
# invoiced for work they never agreed to.


@app.get("/quotes")
def list_quotes(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    with connection() as conn:
        return quotes.newest_first(conn, user_id=user_id)


def _decide_quote(once: Once, quote_id: str, user_id: str, status: str) -> Response:
    def act(conn: Conn) -> dict:
        try:
            quote = quotes.lock(conn, quote_id, user_id=user_id)
        except NotFound as exc:
            raise HTTPException(404, "quote not found") from exc
        if quote["status"] not in ("sent", "expired"):
            raise HTTPException(
                409,
                f"quote is {quote['status']!r} -- only a quote that has actually been sent "
                "can be marked accepted or declined.",
            )
        updated = quotes.decide(conn, quote_id, user_id=user_id, status=status)
        if status == "declined":
            deals.set_stage(conn, quote["deal_id"], user_id=user_id, stage="lost")
        # A decided quote needs no further chasing.
        tasks.cancel_pending(conn, user_id=user_id, kind="quote_chase", subject_id=quote_id)
        return updated

    return once.do(act)


@app.post("/quotes/{quote_id}/accepted")
def accept_quote(
    quote_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """The human records that the client accepted. This is the only thing
    that unlocks invoicing."""
    return _decide_quote(once, quote_id, user_id, "accepted")


@app.post("/quotes/{quote_id}/declined")
def decline_quote(
    quote_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    return _decide_quote(once, quote_id, user_id, "declined")


@app.post("/quotes/{quote_id}/invoice")
def invoice_quote(
    quote_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Raise an invoice against an accepted quote. Queues a send_invoice
    approval -- nothing is sent. No model is involved, so the invoice, its
    card and the run that records them are one transaction."""
    label = "Raise an invoice"

    def act(conn: Conn) -> dict:
        run_id = run_repo.start(
            conn, user_id=user_id, trigger_type="manual", trigger_ref=quote_id
        )
        with run_context(user_id=user_id, run_id=run_id):
            result = raise_invoice(conn, quote_id)
        outcome = f"Raised invoice {result['number']} — waiting for your approval"
        record_step(
            conn, run_id, user_id=user_id, seq=1, text=outcome, tool="draft_invoice",
            payload={"approval_id": result["approval_id"]},
        )
        run_repo.complete(conn, run_id, user_id=user_id, outcome=outcome)
        return result

    try:
        return once.do(act)
    except HTTPException:
        raise
    except Exception as exc:
        record_failure(user_id, label=label, trigger_ref=quote_id, error=exc)
        if isinstance(exc, NotFound):
            raise HTTPException(404, str(exc)) from exc
        if isinstance(exc, ValueError):
            raise HTTPException(400, str(exc)) from exc
        raise


def _invoice(row: dict) -> dict:
    """An invoice as the api says it: what an undo would restore is ours."""
    return {key: value for key, value in row.items() if key != "before_paid"}


@app.get("/invoices")
def list_invoices(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    with connection() as conn:
        return [_invoice(row) for row in invoices.newest_first(conn, user_id=user_id)]


def _record_payment(once: Once, act: Callable[[Conn], dict]) -> Response:
    def told(conn: Conn) -> dict:
        try:
            return _invoice(act(conn))
        except NotFound as exc:
            raise HTTPException(404, "invoice not found") from exc
        except payments.Refused as exc:
            raise HTTPException(409, str(exc)) from exc

    return once.do(told)


@app.post("/invoices/{invoice_id}/paid")
def mark_invoice_paid(
    invoice_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """The human records that the money arrived. Closes the deal as won and
    stops anything that would chase it: an agent that keeps dunning a client
    who already paid is worse than one that never chased at all."""
    return _record_payment(
        once, lambda conn: payments.mark_paid(conn, invoice_id, user_id=user_id)
    )


class UndoPaidRequest(BaseModel):
    #: Which mark to take back, so an old one cannot undo a later payment.
    paid_at: datetime


@app.post("/invoices/{invoice_id}/paid/undo")
def undo_invoice_paid(
    invoice_id: str,
    req: UndoPaidRequest,
    once: Once = Depends(once),
    user_id: str = Depends(get_current_user_id),
) -> Response:
    """It was marked paid by mistake. Puts back what the mark stopped; a
    reminder waits for a yes again."""
    return _record_payment(
        once,
        lambda conn: payments.undo_paid(
            conn, invoice_id, user_id=user_id, paid_at=req.paid_at
        ),
    )


@app.post("/invoices/{invoice_id}/chase", status_code=202, dependencies=DEMO)
def chase_invoice(
    invoice_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Draft the next payment reminder now, rather than waiting for the
    scheduled check. Queues a job and answers with the run to follow, whose
    outcome says what was drafted, or that there is nothing to chase. While
    one is under way, asking again answers with that one."""
    def act(conn: Conn) -> dict:
        try:
            # Locked, so of two clicks at once the second sees the first's job.
            invoices.lock(conn, invoice_id, user_id=user_id)
        except NotFound as exc:
            raise HTTPException(404, "invoice not found") from exc
        return _queued(
            conn, user_id=user_id, kind="chase_invoice", label="Chase a payment",
            trigger_ref=invoice_id, payload={"invoice_id": invoice_id},
        )

    return once.do(act, status_code=202)


# ── approvals ───────────────────────────────────────────────────────────


#: The three lists, which between them hold every card, so none can vanish
#: from all of them. `held` can still be taken back; `approved` has been
#: carried out and its letter is being delivered.
LISTS = {
    "pending": ["pending"],
    "sending": ["held", "approved"],
    "decided": ["executed", "rejected", "failed"],
}


@app.get("/approvals")
def list_approvals(status: str = "pending", user_id: str = Depends(get_current_user_id)) -> list[dict]:
    """`pending` is oldest first, the order to work through them; `decided` is
    the latest 30, newest decision first."""
    if status not in LISTS:
        raise HTTPException(400, f"status must be one of {', '.join(LISTS)}")
    with connection() as conn:
        if status == "decided":
            return approvals.decided(conn, user_id=user_id, statuses=LISTS[status], limit=30)
        waiting = approvals.waiting(conn, user_id=user_id, statuses=LISTS[status])
    return [letters.with_delivery(card) for card in waiting]


@app.get("/approvals/{approval_id}")
def get_approval(approval_id: str, user_id: str = Depends(get_current_user_id)) -> dict:
    """One letter in any state, with what was said before it."""
    with connection() as conn:
        try:
            card = approvals.card(conn, approval_id, user_id=user_id)
        except NotFound as exc:
            raise HTTPException(404, "approval not found") from exc
        return _letter(conn, card, user_id)


def _letter(conn: Conn, card: dict, user_id: str) -> dict:
    # A pitch gets its conversation when it is carried out.
    thread_id = card["payload"].get("thread_id") or card["opened_thread"]
    opportunity_id = card["payload"].get("opportunity_id")
    return {
        "approval": letters.with_delivery(card),
        "thread": thread_id and threads.get(conn, thread_id, user_id=user_id),
        "messages": threads.messages(conn, thread_id, user_id=user_id) if thread_id else [],
        "deal": thread_id and deals.on_thread(conn, thread_id, user_id=user_id),
        "opportunity": opportunity_id
        and opportunities.get(conn, opportunity_id, user_id=user_id),
    }


# ── clients, money, activity ────────────────────────────────────────────


@app.get("/clients")
def list_clients(user_id: str = Depends(get_current_user_id)) -> dict:
    return client_book.listed(user_id)


@app.get("/clients/{thread_id}")
def get_client(thread_id: str, user_id: str = Depends(get_current_user_id)) -> dict:
    """Everything a client's page shows: where they stand, the letter waiting
    on them, what was said, and what they were quoted and owe."""
    with connection() as conn:
        now = clock_now(user_id, conn)
        thread = threads.get(conn, thread_id, user_id=user_id)
        if not thread:
            raise HTTPException(404, "client not found")
        deal = deals.on_thread(conn, thread_id, user_id=user_id)
        owed = lists.money(conn, user_id=user_id, limit=client_book.MOST)
        theirs = [row for row in owed if row["thread_id"] == thread_id]
        card_id = lists.letter_on_thread(conn, thread_id, user_id=user_id)
        letter = card_id and _letter(
            conn, approvals.card(conn, card_id, user_id=user_id), user_id
        )
        return {
            "now": now.isoformat(),
            "client": client_book.one(conn, thread_id, user_id=user_id, now=now),
            "thread": thread,
            "messages": letter["messages"] if letter
            else threads.messages(conn, thread_id, user_id=user_id),
            "deal": deal,
            "letter": letter,
            "money": theirs,
            "check": next(
                (
                    {"kind": task["kind"], "due_at": task["due_at"]}
                    for task in today_repo.coming_up(conn, user_id=user_id, limit=client_book.MOST)
                    if task["thread_id"] == thread_id
                ),
                None,
            ),
            "can_quote": bool(
                deal and deal["stage"] not in ("won", "lost") and not thread["spam_reason"]
                and not quotes.open_for_deal(conn, deal["id"], user_id=user_id)
                # Work already invoiced has its price.
                and not any(row["kind"] == "invoice" for row in theirs)
            ),
        }


@app.get("/money")
def list_money(user_id: str = Depends(get_current_user_id)) -> dict:
    with connection() as conn:
        return {
            "now": clock_now(user_id, conn).isoformat(),
            "rows": lists.money(conn, user_id=user_id, limit=client_book.MOST),
        }


@app.get("/activity")
def list_activity(
    limit: int = 25, offset: int = 0, user_id: str = Depends(get_current_user_id)
) -> dict:
    """What the agent did, newest first, each with who it was about."""
    with connection() as conn:
        return {
            "now": clock_now(user_id, conn).isoformat(),
            "rows": lists.activity(
                conn, user_id=user_id, limit=max(1, min(limit, 100)), offset=max(0, offset)
            ),
            **lists.run_counts(conn, user_id=user_id),
        }


@app.get("/activity/{run_id}")
def get_activity(run_id: str, user_id: str = Depends(get_current_user_id)) -> dict:
    with connection() as conn:
        found = lists.activity_of(conn, run_id, user_id=user_id)
    if not found:
        raise HTTPException(404, "run not found")
    return found


class LetterEdit(BaseModel):
    """The words, and only those: who it goes to and what it does were decided
    when it was drafted, and are what the card shows."""

    model_config = ConfigDict(extra="forbid")

    body: str = Field(pattern=r"\S")


class EditApprovalRequest(BaseModel):
    payload: LetterEdit


def _pending_approval(conn: Conn, approval_id: str, user_id: str) -> dict:
    """The approval, locked until the transaction ends. A second decision on
    it waits here, then finds it decided."""
    try:
        approval = approvals.lock(conn, approval_id, user_id=user_id)
    except NotFound as exc:
        raise HTTPException(404, "approval not found") from exc
    if approval["status"] != "pending":
        # A card still on a screen that the client has since overtaken says so.
        put_aside = approval["status"] == "rejected" and approval["last_error"]
        raise HTTPException(409, put_aside or f"approval is {approval['status']}, not pending")
    return approval


@app.patch("/approvals/{approval_id}")
def edit_approval(
    approval_id: str,
    req: EditApprovalRequest,
    once: Once = Depends(once),
    user_id: str = Depends(get_current_user_id),
) -> Response:
    """Edit the words of a letter before deciding on it. Only one still
    pending can be edited."""
    def act(conn: Conn) -> dict:
        _pending_approval(conn, approval_id, user_id)
        approvals.merge_payload(conn, approval_id, user_id=user_id, changes=req.payload.model_dump())
        return letters.with_delivery(approvals.card(conn, approval_id, user_id=user_id))

    return once.do(act)


@app.post("/approvals/{approval_id}/approve", status_code=202)
def approve(
    approval_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Say yes. Nothing happens for `held_for` seconds, in which it can be
    taken back (`/undo`); then a job carries it out (decisions.py). The run to
    follow ends when the letter is delivered."""
    def act(conn: Conn) -> dict:
        approval = _pending_approval(conn, approval_id, user_id)
        try:
            return decisions.approve(conn, approval)
        except Refused as exc:
            raise HTTPException(409, str(exc)) from exc

    return once.do(act, status_code=202)


@app.post("/approvals/{approval_id}/undo")
def undo_decision(
    approval_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Take back a yes that is still held, or a no."""
    def act(conn: Conn) -> dict:
        try:
            return decisions.take_back(conn, approval_id, user_id=user_id)
        except NotFound as exc:
            raise HTTPException(404, "approval not found") from exc
        except decisions.TooLate as exc:
            raise HTTPException(409, str(exc)) from exc

    return once.do(act)


@app.post("/approvals/{approval_id}/reject")
def reject(
    approval_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    def act(conn: Conn) -> dict:
        return decisions.reject(conn, _pending_approval(conn, approval_id, user_id))

    return once.do(act)


# ── intake ──────────────────────────────────────────────────────────────


class IntakeRequest(BaseModel):
    contact_name: str | None = Field(default=None, max_length=100)
    contact_email: str | None = Field(default=None, max_length=254)
    message: str = Field(min_length=1, max_length=5000)
    #: The honeypot: a field the form hides, so only a program fills it in.
    referral_code: str | None = Field(default=None, max_length=200)
    turnstile_token: str | None = Field(default=None, max_length=2048)


@app.get("/intake/{user_id}")
def intake_details(user_id: str = Depends(intake_workspace)) -> dict:
    """What the public intake form needs to render: who it reaches.

    Public by necessity -- the person filling this in is a stranger with
    no workspace. It returns only what a freelancer would put on their
    own landing page anyway (name, headline, one-line overview) and
    nothing about their pipeline, rates or clients.
    """
    with connection() as conn:
        card = profiles.public_card(conn, user_id=user_id)
    if not card:
        raise HTTPException(404, "this intake link has no profile behind it yet")
    if intake_guard.turnstile_on():
        card = card | {"turnstile_site_key": settings.turnstile_site_key}
    return card


@app.post("/intake/{user_id}", status_code=202)
def intake(
    req: IntakeRequest, request: Request, user_id: str = Depends(intake_workspace)
) -> dict:
    """Public, unauthenticated -- the point of a lead-capture form is
    that strangers can post to it. So it is limited (intake.admit), and what it
    saves is sorted before the agent sees it (requested.intake_message).

    The workspace id is checked first so a mistyped link fails as a clean
    404 rather than inserting orphan rows keyed to a workspace that does
    not exist.

    The message and the job that will read it are saved together, and the
    sender is answered at once, the same way whatever the message turns out
    to be. Whether the agent then manages is the freelancer's business: a run
    that fails says so on their Activity screen, and the conversation is waiting
    for them either way.
    """
    intake_guard.admit(request, workspace=user_id, token=req.turnstile_token)
    with transaction() as conn:
        thread_id = threads.create(
            conn,
            user_id=user_id,
            channel="intake_form",
            contact_name=req.contact_name,
            contact_email=req.contact_email,
        )
        threads.add_message(
            conn, thread_id, user_id=user_id, direction="inbound", body=req.message
        )
        run_id = queue_intake_run(
            conn, user_id=user_id, thread_id=thread_id, honeypot=bool(req.referral_code)
        )

    return {"thread_id": thread_id, "run_id": run_id}


@app.post("/threads/{thread_id}/not-spam", status_code=202, dependencies=DEMO)
def not_spam(
    thread_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """The freelancer says a held message is a real one: it becomes a deal and
    the agent answers it, as if it had never been held."""

    def act(conn: Conn) -> dict:
        try:
            threads.lock(conn, thread_id, user_id=user_id)
        except NotFound as exc:
            raise HTTPException(404, "thread not found") from exc
        thread = threads.get(conn, thread_id, user_id=user_id)
        if not thread or thread["spam_reason"] is None:
            raise HTTPException(409, "this conversation is not held as spam")
        threads.set_spam(conn, thread_id, user_id=user_id, reason=None)
        deal_id = deals.for_thread(conn, thread_id, user_id=user_id) or deals.create(
            conn, user_id=user_id, thread_id=thread_id, source="intake_form"
        )
        run_id = queue_conversation_run(
            conn, user_id=user_id, thread_id=thread_id,
            prompt=(
                f"A new inbound message just arrived on thread {thread_id} "
                f"(deal {deal_id}). Qualify the lead and draft a reply."
            ),
        )
        return {"thread_id": thread_id, "run_id": run_id}

    return once.do(act, status_code=202)


class InboundMessage(BaseModel):
    body: str


@app.post("/threads/{thread_id}/messages", status_code=202, dependencies=DEMO)
def log_inbound(
    thread_id: str,
    req: InboundMessage,
    once: Once = Depends(once),
    user_id: str = Depends(get_current_user_id),
) -> Response:
    """Record a client's answer on an existing conversation.

    Clockwork only reads answers to letters it sent from a connected Gmail
    (inbox.py). A pitch goes out through the board or the address the
    freelancer applied with, so its answer lands there, and this is how it
    comes back in -- paste it, and the agent
    wakes on it exactly as it does for an intake message: qualify the
    lead, then draft the next reply for approval. Saved with the job that
    reads it, so a failed run never loses what the client wrote.
    """
    body = req.body.strip()
    if not body:
        raise HTTPException(422, "Paste the client's message first")

    def act(conn: Conn) -> dict:
        approvals.lock_pending_replies(conn, user_id=user_id, thread_id=thread_id)
        try:
            threads.add_message(conn, thread_id, user_id=user_id, direction="inbound", body=body)
        except NotFound as exc:
            raise HTTPException(404, "thread not found") from exc
        approvals.put_aside_replies(conn, user_id=user_id, thread_id=thread_id)
        deal_id = deals.for_thread(conn, thread_id, user_id=user_id)
        run_id = queue_conversation_run(
            conn, user_id=user_id, thread_id=thread_id,
            prompt=reply_prompt(thread_id, deal_id),
        )
        return {"thread_id": thread_id, "run_id": run_id}

    return once.do(act, status_code=202)


# ── virtual clock ───────────────────────────────────────────────────────
#
# The demo unlock: every time read in the codebase goes through clock.now()
# (see clock.py's own docstring), so pushing a user's offset forward here
# and immediately draining their due tasks makes the follow-up ladder
# fire and become visible in seconds instead of requiring an actual wait.

#: How long /clock/advance runs jobs before it answers. Whatever does not fit
#: stays queued for the worker. Under Vercel's 300s.
ADVANCE_BUDGET_SECONDS = 240.0


class ClockAdvanceRequest(BaseModel):
    days: float = Field(gt=0, le=30, allow_inf_nan=False)


@app.get("/clock")
def get_clock(user_id: str = Depends(get_current_user_id)) -> dict:
    return {"now": clock.now(user_id).isoformat()}


@app.post("/clock/advance", dependencies=DEMO)
def advance_clock(req: ClockAdvanceRequest, user_id: str = Depends(get_current_user_id)) -> dict:
    new_now = clock.advance(user_id, req.days)
    ran = worker.drain(ADVANCE_BUDGET_SECONDS, user_id=user_id).ran
    # It runs whatever else is queued too; only tasks came due.
    return {"now": new_now.isoformat(), "fired": [r for r in ran if "task_id" in r]}


@app.post("/clock/reset")
def reset_clock(user_id: str = Depends(get_current_user_id)) -> dict:
    new_now = clock.reset(user_id)
    return {"now": new_now.isoformat()}


# ── jobs ────────────────────────────────────────────────────────────────


@app.get("/jobs")
def list_jobs(
    response: Response,
    status: str = "dead",
    limit: int = 30,
    offset: int = 0,
    user_id: str = Depends(get_current_user_id),
) -> list[dict]:
    """Jobs in one status, newest first. `dead` is the dead letter list: jobs
    that failed for good or ran out of attempts, each with why."""
    if status not in ("queued", "leased", "succeeded", "dead"):
        raise HTTPException(400, "status must be queued, leased, succeeded or dead")
    return paginate(jobs.listed, response, limit, offset, user_id=user_id, status=status)


@app.post("/jobs/{job_id}/retry")
def retry_job(
    job_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    def act(conn: Conn) -> dict:
        job = jobs.retry_dead(conn, job_id, user_id=user_id, more_attempts=worker.RETRY_ATTEMPTS)
        if job is None:
            if jobs.get(conn, job_id, user_id=user_id) is not None:
                raise HTTPException(409, "only a dead job can be retried")
            raise HTTPException(404, "job not found")
        if job["payload"].get("run_id"):
            run_repo.reopen(conn, job["payload"]["run_id"], user_id=user_id)
        return job

    return once.do(act)


# ── the ops page ────────────────────────────────────────────────────────


@app.get("/ops")
def get_ops(_: str = Depends(owner_only)) -> dict:
    """Queue, model and approval numbers across every workspace. Whoever runs
    the deployment only (OWNER_USER_ID); to anyone else it is not there."""
    return ops.report()


# ── the worker, for serverless hosting ──────────────────────────────────
#
# Vercel keeps no process between requests for `python -m clockwork.worker`
# to live in, so something outside calls this: pg_cron on the database every
# minute in which there is work (infra/supabase/worker-cron.sql), and a
# GitHub Action now and then as a backup.

#: How long one call runs jobs. A job is only started if its kind's recent
#: p95 fits in what is left, so the call answers before Vercel's 300s limit.
DRAIN_BUDGET_SECONDS = 240.0


@app.post("/internal/worker/drain")
def drain_jobs(authorization: str | None = Header(default=None)) -> dict:
    if not settings.cron_secret:
        # 503 rather than 401: the caller did nothing wrong, the deployment
        # is missing a variable, and saying so saves a debugging session.
        raise HTTPException(503, "CRON_SECRET is not configured on this deployment")
    if not cron_authorized(authorization, settings.cron_secret):
        raise HTTPException(401, "Missing or wrong scheduler secret")

    done = worker.drain(DRAIN_BUDGET_SECONDS)
    return {
        "ran": len(done.ran),
        "reaped": done.reaped,
        "promoted": done.promoted,
        "results": done.ran,
    }
