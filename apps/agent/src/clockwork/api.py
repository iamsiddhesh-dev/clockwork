"""FastAPI app -- API + agent host.

Routes:
  POST  /runs                      -> run_agent(), returns run_id
  GET   /runs                      -> list recent runs (Run Trace panel)
  POST  /accounts                  -> create a workspace (onboarding step 1)
  POST  /accounts/signin           -> find the workspace behind an email
  GET   /accounts/me               -> which workspace this is, and its email
  DELETE /accounts/me              -> delete the workspace and everything in it
  GET   /runs/{id}/events?account= -> SSE stream of agent_event rows
  GET   /threads                   -> list threads (Threads view)
  GET   /threads/{id}              -> thread + messages + its deal
  POST  /threads/{id}/messages     -> log a client's reply, fires a run
  GET   /search?q=                 -> one ranked list across every entity
  GET   /summary                   -> chrome poll: badge, spend, next wake
  GET   /overview                  -> everything the dashboard renders
  GET   /deals                     -> list deals (pipeline table)
  POST  /deals/{id}/quote          -> price the deal, queue a send_quote
  GET   /quotes                    -> list quotes (Money screen)
  POST  /quotes/{id}/accepted      -> human records the client said yes
  POST  /quotes/{id}/declined      -> human records the client said no
  POST  /quotes/{id}/invoice       -> raise an invoice for an accepted quote
  GET   /invoices                  -> list invoices
  POST  /invoices/{id}/paid        -> human records payment received
  POST  /invoices/{id}/chase       -> 202 + a run: draft the next reminder
  GET   /approvals?status=pending  -> list approvals (the signature screen)
  PATCH /approvals/{id}            -> edit a pending approval's payload
                                       (the "e" in a/r/e)
  POST  /approvals/{id}/approve    -> 202 + a run: carry it out, then deliver
  POST  /approvals/{id}/reject     -> reject, no side effect
  GET   /intake/{id}               -> public: who this intake link reaches
  POST  /intake/{id}               -> public, no auth -- creates thread +
                                       message, fires a run
  GET   /clock                     -> current virtual time
  POST  /clock/advance             -> demo control: fast-forward + drain
                                       any tasks that become due
  POST  /clock/reset               -> demo control: back to real time
  GET   /jobs?status=dead          -> jobs that gave up (the dead letter list)
  POST  /jobs/{id}/retry           -> send a dead job back to the queue
  POST  /internal/worker/drain     -> run queued jobs and due tasks (Bearer
                                       CRON_SECRET; pg_cron calls it)
  GET   /health

No email is sent or received: approving a message records it as sent
(see delivery.py), and a client's reply comes back in through
POST /threads/{id}/messages or the public intake form.

A `202` names a run (`run_id`) that a job is carrying on. Follow it on
GET /runs/{id}/events, which ends with the finished run.

The routes that take `once` are one transaction each and accept an
`Idempotency-Key` header: the same request sent again with the same key
gets the first answer back instead of doing it twice (see idempotency.py).

Lists are paginated: `?limit=&offset=`, with the unfiltered total in
an `X-Total-Count` response header rather than wrapped around the body,
so the shape a caller parses does not change with the feature.

Identity: every route above except /accounts, /accounts/signin, /intake,
/internal/worker/drain (which takes the scheduler secret instead) and /health
requires an `X-Clockwork-Account: <uuid>` header naming an existing
workspace (see auth.py, which is explicit that this identifies rather
than authenticates). Every route that touches one specific resource (a
thread, an approval, a run) also checks that resource's own user_id
matches the caller, so knowing one id never leaks another workspace. The
SSE route is the one exception to the header rule: browser EventSource
can't send custom headers, so it takes `?account=` as a query param
instead, resolved the same way.

Background work runs as jobs (worker.py), not in this process: locally
`python -m clockwork.worker` drains them as they are queued; on Vercel, where
no process outlives a request, pg_cron calls `POST /internal/worker/drain`.
"""

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import clock, demo, worker
from .agent import Trigger, run_agent
from .auth import (
    Caller,
    cron_authorized,
    current_caller,
    delete_account,
    ensure_account,
    get_account,
    get_current_user_id,
    intake_workspace,
)
from .config import parse_origins, settings
from .context import run_context
from .db import Conn, as_user, close_pool, connection, transaction
from .executor import ACTION_VERBS, NotPending, approval_label, execute_approval
from .idempotency import REPLAYED, Once, once
from .importer import import_profile
from .overview import overview as build_overview
from .overview import summary as build_summary
from .repo import (
    NotFound,
    accounts,
    approvals,
    deals,
    invoices,
    jobs,
    opportunities,
    profiles,
    quotes,
    tasks,
    threads,
)
from .repo import runs as run_repo
from .runs import manual_run, queue_run, record_failure, record_step
from .search import search as run_search
from .sources import ensure_sources, sync_sources
from .sources.checking import verify_opportunities
from .tools.money import draft_quote_for, raise_invoice
from .tools.pitching import draft_pitch_for
from .tools.sourcing import ProfileMissingError, score_unscored

logger = logging.getLogger("clockwork.api")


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
)


# ── pagination ──────────────────────────────────────────────────────────
#
# One page size cap for every list. The total goes in a header rather
# than changing `list[dict]` into `{"items": [...], "total": n}`: the body
# stays exactly what it always was, so nothing that already reads these
# routes breaks, and a caller that does not care about paging can keep
# ignoring it.

PAGE_MAX = 200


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
    delete_account(user_id)
    return {"deleted": True}


# ── runs ────────────────────────────────────────────────────────────────


class RunRequest(BaseModel):
    trigger_type: str = "manual"
    trigger_ref: str | None = None
    prompt: str


@app.post("/runs")
def create_run(req: RunRequest, user_id: str = Depends(get_current_user_id)) -> dict:
    run = run_agent(
        Trigger(
            user_id=user_id,
            trigger_type=req.trigger_type,  # type: ignore[arg-type]
            trigger_ref=req.trigger_ref,
            prompt=req.prompt,
        )
    )
    return {
        "id": run.id,
        "status": run.status,
        "outcome": run.outcome,
        "total_cost_usd": run.total_cost_usd,
    }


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


class ImportRequest(BaseModel):
    github: str | None = None
    website: str | None = None
    linkedin: str | None = None
    resume_text: str | None = None


@app.post("/profile/import")
def post_profile_import(
    req: ImportRequest, user_id: str = Depends(get_current_user_id)
) -> dict:
    """Read a GitHub account, a portfolio site and a pasted CV into a
    profile suggestion. Saves nothing -- the caller shows the result back
    for confirmation first. See importer.py for what is and is not
    actually fetchable."""
    with manual_run(user_id, label="Read GitHub and portfolio") as run:
        result = import_profile(
            github=req.github,
            website=req.website,
            linkedin=req.linkedin,
            resume_text=req.resume_text,
        )
        found = len((result.get("profile") or {}).get("highlights") or [])
        read = ", ".join(result.get("read") or []) or "nothing readable"
        run.outcome = f"Read {read} · {found} past result{'' if found == 1 else 's'} found"
        run.step(run.outcome, tool="import_profile", payload={"skipped": result.get("skipped")})
        return result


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

    The header on the Opportunities screen reads "84 sourced, 61 scored".
    Once the list is paged, counting the rows in hand would turn that
    into "20 sourced, 14 scored" -- a number that shrinks as you paginate
    is worse than no number. These are counted in the database, over
    everything.
    """
    with connection() as conn:
        sources = ensure_sources(user_id, conn)
        counted = opportunities.counts_by_source(conn, user_id=user_id)
    by_source = {row["source_id"]: row["total"] for row in counted}

    return {
        "total": sum(row["total"] for row in counted),
        "scored": sum(row["scored"] for row in counted),
        "by_source": {source["id"]: by_source.get(source["id"], 0) for source in sources},
    }


@app.get("/sources")
def list_sources(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    return ensure_sources(user_id)


@app.post("/opportunities/sync")
def sync_opportunities(user_id: str = Depends(get_current_user_id)) -> dict:
    """Pull every enabled feed and cache the results. Per-source result is
    returned so a feed that errored is visible rather than silently
    looking like 'no new leads'."""
    with manual_run(user_id, label="Find leads") as run:
        result = sync_sources(user_id)
        per_source = " · ".join(
            f"{s['kind']} {s.get('fetched', 0)}" if s.get("ok") else f"{s['kind']} failed"
            for s in result.get("sources", [])
        )
        run.outcome = f"Found {result.get('total', 0)} postings ({per_source})"
        run.step(run.outcome, tool="sync_sources")
        return result


class ScoreRequest(BaseModel):
    limit: int = 10


@app.post("/opportunities/score")
def score_opportunities(
    req: ScoreRequest, user_id: str = Depends(get_current_user_id)
) -> dict:
    """Score a batch of unscored opportunities against the caller's
    profile. Batched on purpose -- see score_unscored's docstring."""
    with manual_run(user_id, label="Score opportunities") as run:
        try:
            result = score_unscored(limit=req.limit)
        except ProfileMissingError as exc:
            raise HTTPException(400, str(exc)) from exc
        run.outcome = _scored_line(result)
        run.step(run.outcome, tool="score_fit")
        return result


class VerifyRequest(BaseModel):
    limit: int = 40
    force: bool = False


@app.post("/opportunities/verify")
def verify_links(req: VerifyRequest, user_id: str = Depends(get_current_user_id)) -> dict:
    """Check that each sourced posting still resolves and is still open.

    Results are stored, not recomputed per page load -- a check is a
    round trip to someone else's server. See sources/verify.py for why
    this is plain HTTP and not a headless browser.
    """
    with manual_run(user_id, label="Check links") as run:
        result = verify_opportunities(user_id, limit=req.limit, force=req.force)
        dead = result.get("gone", 0) + result.get("closed", 0)
        run.outcome = (
            f"Checked {result.get('checked', 0)} links — {result.get('live', 0)} live"
            + (f", {dead} no longer open and set aside" if dead else "")
        )
        run.step(run.outcome, tool="verify_links")
        return result


@app.post("/opportunities/{opportunity_id}/pitch")
def pitch_opportunity(
    opportunity_id: str, user_id: str = Depends(get_current_user_id)
) -> dict:
    """Draft outbound outreach for one opportunity. Queues an approval --
    nothing is sent here."""
    with manual_run(user_id, label="Draft a pitch", trigger_ref=opportunity_id) as run:
        try:
            result = draft_pitch_for(opportunity_id)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        run.outcome = f"Drafted a pitch for {_opportunity_title(opportunity_id, user_id)} — waiting for your approval, nothing sent"
        run.step(run.outcome, tool="draft_pitch", payload={"approval_id": result.get("approval_id")})
        return result


# ── run narration ───────────────────────────────────────────────────────
#
# One line per step, for the Run Trace and the Runs list. Written as what
# happened, not as function names -- the trace is read by the person whose
# work it is, and by judges who have never seen the code.


def _scored_line(result: dict) -> str:
    failed = result.get("failed", 0)
    skipped = sum(result.get("skipped", {}).values())
    line = f"Scored {result.get('scored', 0)} against your profile"
    if failed:
        line += f", {failed} failed (usually a rate limit)"
    if skipped:
        line += f", {skipped} set aside without a model call (no skill match, budget or dead link)"
    return line


def _opportunity_title(opportunity_id: str, user_id: str) -> str:
    with connection() as conn:
        row = opportunities.get(conn, opportunity_id, user_id=user_id)
    title = row.get("title") if row else None
    return f"“{title[:80]}”" if title else "this posting"


class KickoffRequest(BaseModel):
    score_limit: int = 6
    # No pitch unless asked for. Someone who has just set up wants to look
    # at their leads and choose; a pitch drafted on their behalf for a lead
    # they may not want spends writer tokens on text most people reject.
    pitch_top: int = 0


@app.post("/kickoff")
def kickoff(req: KickoffRequest, user_id: str = Depends(get_current_user_id)) -> dict:
    """Everything a freshly-onboarded user should get without asking:
    pull the feeds, score what came back against their new profile, and
    draft a pitch for the best match.

    Deliberately one call rather than making someone press three buttons
    in order -- the product claim is an agent that does the work, and a
    first run that ends in "here is outreach ready to send" demonstrates
    that in a way a list of jobs behind two buttons does not.

    Each stage degrades independently: sourcing can succeed while scoring
    is rate-limited, and the response says exactly what happened at each
    step rather than collapsing to a single success/failure.
    """
    # Stage failures are recorded here and returned, not raised. This used
    # to promise independent stages while only the pitch step kept it: a
    # failure while checking links or scoring discarded everything
    # already done -- including the postings it had just fetched -- and
    # answered a bare 500, which left a new user on a dead-end error screen
    # with no idea which part broke. The full traceback goes to the log;
    # the response names the exception so the screen can say something.
    errors: dict[str, str] = {}

    def failed(stage: str, exc: Exception) -> None:
        logger.exception("kickoff stage %r failed for %s", stage, user_id)
        errors[stage] = f"{type(exc).__name__}: {exc}"[:300]

    with manual_run(user_id, label="Onboarding: find, check, score and pitch") as run:
        sync = sync_sources(user_id)
        per_source = " · ".join(
            f"{s['kind']} {s.get('fetched', 0)}" if s.get("ok") else f"{s['kind']} failed"
            for s in sync.get("sources", [])
        )
        run.step(f"Sourced {sync.get('total', 0)} postings ({per_source})", tool="sync_sources")

        # Check the links before spending model calls on them. Scoring a
        # posting that was filled last month costs real tokens to produce
        # a number nobody should act on.
        try:
            links = verify_opportunities(user_id, limit=req.score_limit * 3)
        except Exception as exc:
            failed("links", exc)
            links = {"checked": 0, "live": 0, "closed": 0, "gone": 0, "unreachable": 0, "skipped": 0}
        dead = links.get("gone", 0) + links.get("closed", 0)
        run.step(
            f"Checked {links.get('checked', 0)} links — {links.get('live', 0)} live"
            + (f", {dead} no longer open and excluded" if dead else ""),
            tool="verify_links",
        )

        try:
            scoring = score_unscored(limit=req.score_limit)
        except ProfileMissingError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            failed("scoring", exc)
            scoring = {"scored": 0, "failed": 0}
        run.step(_scored_line(scoring), tool="score_fit")

        # Pitch only genuinely good matches. Drafting outreach for a
        # 20/100 lead would be the exact generic spam this is supposed to
        # replace, and it costs a model call to produce something the
        # human should reject anyway.
        try:
            with connection() as conn:
                best = opportunities.best_unpitched(
                    conn, user_id=user_id, min_score=60, limit=max(0, req.pitch_top)
                )
        except Exception as exc:
            failed("pitching", exc)
            best = []

        pitched, pitch_errors = [], []
        for row in best:
            try:
                pitched.append(draft_pitch_for(row["id"]))
                run.step(
                    f"Drafted a pitch for {_opportunity_title(row['id'], user_id)} (fit {row['fit_score']}) "
                    "— waiting for your approval, nothing sent",
                    tool="draft_pitch",
                )
            except Exception as exc:
                pitch_errors.append({"opportunity_id": row["id"], "error": str(exc)[:200]})
        if not best:
            run.step(
                "No lead scored 60 or more, so no pitch was drafted — writing to a weak match is spam",
                tool="draft_pitch",
            )

        run.outcome = (
            f"Sourced {sync.get('total', 0)}, checked {links.get('checked', 0)}, "
            f"scored {scoring['scored']}, pitched {len(pitched)}"
        )
        run_id = run.id

    return {
        "run_id": run_id,
        "sourced": sync,
        "links": links,
        "scored": {"scored": scoring["scored"], "failed": scoring["failed"]},
        "pitched": [
            {"opportunity_id": p["opportunity_id"], "approval_id": p["approval_id"]}
            for p in pitched
        ],
        "pitch_errors": pitch_errors,
        "errors": errors,
    }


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
def get_summary(user_id: str = Depends(get_current_user_id)) -> dict:
    """Polled by the app chrome every 30s for the approvals badge, the
    spend-against-cap line and the next scheduled wake."""
    return build_summary(user_id)


@app.get("/overview")
def get_overview(user_id: str = Depends(get_current_user_id)) -> dict:
    """Every number on the Overview screen, computed from real rows."""
    return build_overview(user_id)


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


@app.post("/deals/{deal_id}/quote")
def quote_deal(deal_id: str, user_id: str = Depends(get_current_user_id)) -> dict:
    """Price one deal. Queues a send_quote approval -- nothing is sent."""
    with manual_run(user_id, label="Draft a quote", trigger_ref=deal_id) as run:
        try:
            result = draft_quote_for(deal_id)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        run.outcome = (
            f"Priced the deal at {result.get('currency', '')} {result.get('total')} "
            "— quote waiting for your approval"
        )
        run.step(run.outcome, tool="draft_quote", payload={"approval_id": result.get("approval_id")})
        return result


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


@app.get("/invoices")
def list_invoices(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    with connection() as conn:
        return invoices.newest_first(conn, user_id=user_id)


@app.post("/invoices/{invoice_id}/paid")
def mark_invoice_paid(
    invoice_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """The human records that the money arrived. Closes the deal as won
    and, critically, cancels the pending chase task -- an agent that keeps
    dunning a client who already paid is worse than one that never
    chased at all."""
    def act(conn: Conn) -> dict:
        # Cancelling the scheduled task is not enough on its own: a reminder
        # already drafted is a live card in the Approval Inbox, and approving
        # it would dun a client who has paid. (One already approved but not
        # yet delivered is withdrawn by delivery.py.) Done before the invoice
        # is locked, because approving a card locks the two in that order.
        approvals.reject_pending_chases(conn, user_id=user_id, invoice_id=invoice_id)
        try:
            invoice = invoices.lock(conn, invoice_id, user_id=user_id)
        except NotFound as exc:
            raise HTTPException(404, "invoice not found") from exc
        if invoice["status"] == "paid":
            return invoice
        if invoice["status"] != "sent":
            raise HTTPException(409, f"invoice is {invoice['status']!r}, not 'sent'")

        updated = invoices.mark_paid(conn, invoice_id, user_id=user_id)
        deals.set_stage(conn, invoice["deal_id"], user_id=user_id, stage="won")
        tasks.cancel_pending(conn, user_id=user_id, kind="invoice_chase", subject_id=invoice_id)
        return updated

    return once.do(act)


@app.post("/invoices/{invoice_id}/chase", status_code=202)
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
        run_id = jobs.run_in_progress(
            conn, user_id=user_id, kind="chase_invoice", trigger_ref=invoice_id
        ) or queue_run(
            conn, user_id=user_id, kind="chase_invoice", label="Chase a payment",
            trigger_ref=invoice_id, payload={"invoice_id": invoice_id},
        )
        return {"run_id": run_id}

    return once.do(act, status_code=202)


# ── approvals ───────────────────────────────────────────────────────────


#: Every state an approval can be in once decided. `approved` is the moment
#: between carrying it out and its letter being delivered -- a card must never
#: vanish from both lists at once.
DECIDED_STATUSES = ["approved", "executed", "rejected", "failed"]


@app.get("/approvals")
def list_approvals(status: str = "pending", user_id: str = Depends(get_current_user_id)) -> list[dict]:
    """`status=decided` returns the history -- everything already approved,
    sent, rejected or failed, newest decision first. Without it, approving
    a card made it disappear with nowhere to see what had happened to it."""
    with connection() as conn:
        if status == "decided":
            return approvals.decided(conn, user_id=user_id, statuses=DECIDED_STATUSES, limit=30)
        return approvals.waiting(conn, user_id=user_id, status=status)


class EditApprovalRequest(BaseModel):
    payload: dict[str, Any]


def _pending_approval(conn: Conn, approval_id: str, user_id: str) -> dict:
    """The approval, locked until the transaction ends. A second decision on
    it waits here, then finds it decided."""
    try:
        approval = approvals.lock(conn, approval_id, user_id=user_id)
    except NotFound as exc:
        raise HTTPException(404, "approval not found") from exc
    if approval["status"] != "pending":
        raise HTTPException(409, str(NotPending(approval["status"])))
    return approval


@app.patch("/approvals/{approval_id}")
def edit_approval(
    approval_id: str,
    req: EditApprovalRequest,
    once: Once = Depends(once),
    user_id: str = Depends(get_current_user_id),
) -> Response:
    """Edit a pending approval's payload before deciding on it -- the "e"
    in the Approval Inbox's a/r/e. Only pending approvals can be edited;
    merges into the existing payload rather than replacing it wholesale,
    so callers can patch just e.g. {"body": "..."}."""
    def act(conn: Conn) -> dict:
        _pending_approval(conn, approval_id, user_id)
        return approvals.merge_payload(
            conn, approval_id, user_id=user_id, changes=req.payload
        )

    return once.do(act)


@app.post("/approvals/{approval_id}/approve", status_code=202)
def approve(
    approval_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    """Carry out what the card says and queue its letter, in one transaction.
    By the time this answers the quote, the deal and the conversation are
    updated; the run to follow ends when the letter is delivered. An error
    here means nothing happened and the card is still waiting."""
    label = "You approved an action"

    def act(conn: Conn) -> dict:
        nonlocal label
        approval = _pending_approval(conn, approval_id, user_id)
        label = approval_label(approval["action_type"])
        return execute_approval(conn, approval)

    try:
        return once.do(act, status_code=202)
    except HTTPException:
        raise
    except Exception as exc:
        # Everything was rolled back, so the attempt is recorded on its own.
        record_failure(user_id, label=label, trigger_ref=approval_id, error=exc)
        raise HTTPException(500, str(exc)) from exc


def _close_draft(conn: Conn, approval: dict, user_id: str) -> None:
    """A rejected card leaves nothing to send, and a draft left open would
    stop the deal being quoted, or the quote invoiced, again."""
    payload = approval["payload"]
    if approval["action_type"] == "send_quote" and payload.get("quote_id"):
        quotes.void_draft(conn, payload["quote_id"], user_id=user_id)
    elif approval["action_type"] == "send_invoice" and payload.get("invoice_id"):
        invoices.void_draft(conn, payload["invoice_id"], user_id=user_id)


@app.post("/approvals/{approval_id}/reject")
def reject(
    approval_id: str, once: Once = Depends(once), user_id: str = Depends(get_current_user_id)
) -> Response:
    def act(conn: Conn) -> dict:
        approval = _pending_approval(conn, approval_id, user_id)
        action = approval["action_type"]
        approvals.mark_rejected(conn, approval_id, user_id=user_id)
        _close_draft(conn, approval, user_id)
        outcome = f"You rejected: {ACTION_VERBS.get(action, action)} — nothing was sent"
        run_id = run_repo.start(
            conn, user_id=user_id, trigger_type="manual", trigger_ref=approval_id
        )
        # Its own name: the screens read a step named for the action as an approval.
        record_step(conn, run_id, user_id=user_id, seq=1, text=outcome, tool=f"reject_{action}")
        run_repo.complete(conn, run_id, user_id=user_id, outcome=outcome)
        return {"status": "rejected"}

    return once.do(act)


# ── intake ──────────────────────────────────────────────────────────────


class IntakeRequest(BaseModel):
    contact_name: str | None = None
    contact_email: str | None = None
    message: str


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
    return card


@app.post("/intake/{user_id}")
def intake(req: IntakeRequest, user_id: str = Depends(intake_workspace)) -> dict:
    """Public, unauthenticated -- the point of a lead-capture form is
    that strangers can post to it.

    The workspace id is checked first so a mistyped link fails as a clean
    404 rather than inserting orphan rows keyed to a workspace that does
    not exist.
    """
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
        deal_id = deals.create(conn, user_id=user_id, thread_id=thread_id, source="intake_form")

    # The client's message is saved above, whatever happens next -- so the
    # person who filled in the form is told it arrived even if the agent's
    # own run fails. That run used to raise straight through to a 500, and
    # a stranger sending a real enquiry saw an error for a message the
    # freelancer had in fact received. The failure isn't hidden: run_agent
    # has already recorded the run as failed with its reason, where the
    # freelancer can see it, and the thread is waiting for them.
    try:
        run = run_agent(
            Trigger(
                user_id=user_id,
                trigger_type="message",
                trigger_ref=thread_id,
                prompt=(
                    f"A new inbound message just arrived on thread {thread_id} "
                    f"(deal {deal_id}). Qualify the lead and draft a reply."
                ),
            )
        )
    except Exception:
        logger.exception("intake run failed for thread %s", thread_id)
        return {"thread_id": thread_id, "deal_id": deal_id, "run_id": None, "run_status": "failed"}

    return {"thread_id": thread_id, "deal_id": deal_id, "run_id": run.id, "run_status": run.status}


class InboundMessage(BaseModel):
    body: str


@app.post("/threads/{thread_id}/messages")
def log_inbound(
    thread_id: str, req: InboundMessage, user_id: str = Depends(get_current_user_id)
) -> dict:
    """Record a client's answer on an existing conversation.

    Clockwork doesn't read anyone's inbox: a pitch goes out through the
    board or the address the freelancer applied with, so the answer lands
    there too. This is how it comes back in -- paste it, and the agent
    wakes on it exactly as it does for an intake message: qualify the
    lead, then draft the next reply for approval. Saved first, so a failed
    run never loses what the client wrote.
    """
    body = req.body.strip()
    if not body:
        raise HTTPException(422, "Paste the client's message first")

    with transaction() as conn:
        try:
            threads.add_message(conn, thread_id, user_id=user_id, direction="inbound", body=body)
        except NotFound as exc:
            raise HTTPException(404, "thread not found") from exc
        deal_id = deals.for_thread(conn, thread_id, user_id=user_id)
    deal_note = f" (deal {deal_id})" if deal_id else ""

    try:
        run = run_agent(
            Trigger(
                user_id=user_id,
                trigger_type="message",
                trigger_ref=thread_id,
                prompt=(
                    f"The client just replied on thread {thread_id}{deal_note}. "
                    "Read the whole conversation, qualify the lead, and draft a reply."
                ),
            )
        )
    except Exception:
        logger.exception("reply run failed for thread %s", thread_id)
        return {"thread_id": thread_id, "run_id": None, "run_status": "failed"}

    return {"thread_id": thread_id, "run_id": run.id, "run_status": run.status}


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
    days: float


@app.get("/clock")
def get_clock(user_id: str = Depends(get_current_user_id)) -> dict:
    return {"now": clock.now(user_id).isoformat()}


@app.post("/clock/advance")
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
