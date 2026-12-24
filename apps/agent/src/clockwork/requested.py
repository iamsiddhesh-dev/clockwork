"""Work a person started with a button, done by the worker.

The route opens a run, queues a job that names it and answers `202` with the
run's id (`runs.queue_run`); the screen follows the run. These are the jobs.
Each returns `{"outcome": ...}`, the line the run ends with, and each must be
safe to run twice (worker.py).

A screen that needs more than that line reads it from the run's last step
(`payload.result`), which arrives on the same event stream. See
docs/adr/0010-async-routes.md.

"No" is an answer, not a failure: a draft the rules forbid ends the run as
completed, with the reason for its outcome. A run fails only when something
broke.
"""

import logging

from . import intake
from .agent import Trigger, run_agent
from .db import connection, transaction
from .importer import import_profile as read_links
from .repo import NotFound, approvals, deals, opportunities, threads
from .repo import runs as run_repo
from .retry import long_wait, root_rate_limit_error, transient_error
from .runs import RunRecord
from .sources import sync_sources as fetch_sources
from .sources.checking import verify_opportunities
from .steps import hold_run
from .tools.approvals import Refused
from .tools.money import chase_payment_for, draft_quote_for
from .tools.pitching import draft_pitch_for
from .tools.sourcing import (
    ProfileMissingError,
    ai_scored,
    choose_unscored,
    score_by_keyword,
    score_in_batches,
)

logger = logging.getLogger("clockwork.requested")


def _record(job: dict) -> RunRecord:
    return RunRecord(job["payload"]["run_id"], job["user_id"])


def _finish(job: dict, outcome: str, *, tool: str, result: dict | None = None) -> dict:
    """The run's last step: what came of it, and what a screen needs to show it."""
    _record(job).step(outcome, tool=tool, payload=None if result is None else {"result": result})
    return {"outcome": outcome}


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def chase_invoice(job: dict) -> dict:
    """A `chase_invoice` job: draft the next payment reminder now. Run again,
    it finds the reminder it drafted waiting for approval and stops."""
    result = chase_payment_for(job["payload"]["invoice_id"])
    if result.get("action") == "chase_drafted":
        stock = ", standard wording" if result.get("written_by") == "template" else ""
        outcome = (
            f"Drafted a payment reminder ({result.get('days_overdue')} days overdue{stock}) "
            "— waiting for your approval"
        )
    else:
        outcome = f"Nothing to chase: {result.get('reason')}"
    return _finish(job, outcome, tool="chase_payment")


def sync_sources(job: dict) -> dict:
    """A `sync_sources` job: fetch every job board. Run again, it refreshes the
    postings already held and keeps their scores."""
    result = fetch_sources(job["user_id"])
    per_source = " · ".join(
        f"{s['kind']} {s.get('fetched', 0)}" if s.get("ok") else f"{s['kind']} failed"
        for s in result.get("sources", [])
    )
    outcome = f"Found {result.get('total', 0)} postings ({per_source})"
    return _finish(job, outcome, tool="sync_sources", result=result)


def verify_links(job: dict) -> dict:
    """A `verify_links` job: check that postings are still open. Run again, it
    checks again (or skips what is fresh) and records the same kind of answer."""
    payload = job["payload"]
    result = verify_opportunities(job["user_id"], limit=payload["limit"], force=payload["force"])
    dead = result.get("gone", 0) + result.get("closed", 0)
    outcome = (
        f"Checked {_plural(result.get('checked', 0), 'link')} — {result.get('live', 0)} live"
        + (f", {dead} no longer open and set aside" if dead else "")
    )
    return _finish(job, outcome, tool="verify_links", result=result)


def _worth_another_attempt(job: dict, exc: Exception) -> bool:
    # A wait for a model costs no attempt (worker.py), so it is always worth
    # coming back from.
    if root_rate_limit_error(exc) is not None:
        return True
    return transient_error(exc) is not None and job["attempts"] < job["max_attempts"]


def score_opportunities(job: dict) -> dict:
    """A `score_opportunities` job: score a batch of leads against the profile.

    What to score is chosen once and written on the run, then scored a few at a
    time, each batch saved as it comes back. Run again, it takes the same
    choice and does what is still unscored, so no posting is paid for twice and
    a retry never picks a second lot.

    If no model will have room for a while, what is left is placed by keyword
    so the screen has an order to show, and the job waits (worker.py) to have a
    model score it properly.
    """
    user_id, record = job["user_id"], _record(job)
    with connection() as conn:
        steps = run_repo.events(conn, record.id, user_id=user_id)
    plan = next((s["payload"] for s in steps if "chosen" in s["payload"]), None)

    def chosen_rows(ids: list[str]) -> list[dict]:
        with connection() as conn:
            return opportunities.by_ids(conn, ids, user_id=user_id)

    def unscored(rows: list[dict]) -> list[dict]:
        return [r for r in rows if not ai_scored(r) and r["status"] != "dismissed"]

    try:
        if plan is None:
            rows, skipped = choose_unscored(job["payload"]["limit"])
            plan = {"chosen": [r["id"] for r in rows], "skipped": skipped}
            record.step(f"Picked {_plural(len(rows), 'posting')} to score", payload=plan)

        chosen: list[str] = plan["chosen"]

        def progress() -> None:
            done = sum(map(ai_scored, chosen_rows(chosen)))
            record.step(f"Scored {done} of {len(chosen)}")

        try:
            score_in_batches(
                unscored(chosen_rows(chosen)),
                retry=lambda exc: _worth_another_attempt(job, exc),
                after_batch=progress,
            )
        except Exception as exc:
            # Only the ones with no score at all: a second wait changes nothing.
            left = [r for r in unscored(chosen_rows(chosen)) if r["fit_score"] is None]
            if long_wait(exc) is not None and left:
                count = score_by_keyword(left)
                record.step(
                    f"Scored {_plural(count, 'posting')} by keyword only, not AI-scored: "
                    "no model has room. They will be scored properly when one does."
                )
            raise
    except ProfileMissingError as exc:
        return _finish(job, str(exc), tool="score_fit")

    rows = chosen_rows(chosen)
    scores = [r["fit_score"] for r in rows if ai_scored(r)]
    result = {
        "scored": len(scores),
        "failed": len(unscored(rows)),
        "skipped": plan["skipped"],
        "fit_scores": scores,
    }
    return _finish(job, _scored_line(result), tool="score_fit", result=result)


def _scored_line(result: dict) -> str:
    skipped = sum(result["skipped"].values())
    line = f"Scored {result['scored']} against your profile"
    if result["failed"]:
        line += f", {result['failed']} failed (usually a rate limit)"
    if skipped:
        line += f", {skipped} set aside without a model call (no skill match, budget or dead link)"
    return line


def import_profile(job: dict) -> dict:
    """An `import_profile` job: read a GitHub account and a portfolio site into
    a suggested profile. Saves nothing to the profile, so running it again
    costs a second read and changes nothing."""
    result = read_links(**job["payload"]["inputs"])
    found = len((result.get("profile") or {}).get("highlights") or [])
    read = ", ".join(result.get("read") or []) or "nothing readable"
    outcome = f"Read {read} · {_plural(found, 'past result')} found"
    if result.get("summarised") is False:
        outcome += " · not summarised, no model had room"
    return _finish(job, outcome, tool="import_profile", result=result)


def draft_pitch(job: dict) -> dict:
    """A `draft_pitch` job. Run again, it finds the pitch it queued and stops."""
    user_id, opportunity_id = job["user_id"], job["payload"]["opportunity_id"]
    try:
        result = draft_pitch_for(opportunity_id)
    except (Refused, NotFound) as exc:
        return _finish(job, f"No pitch drafted: {exc}", tool="draft_pitch")
    with connection() as conn:
        row = opportunities.get(conn, opportunity_id, user_id=user_id)
    title = (row or {}).get("title")
    what = f"“{title[:80]}”" if title else "this posting"
    if result.get("already_drafted") and not result["by_this_run"]:
        outcome = f"There is already a pitch for {what}, so none was drafted"
    else:
        outcome = f"Drafted a pitch for {what} — waiting for your approval, nothing sent"
    return _finish(job, outcome, tool="draft_pitch", result={"approval_id": result["approval_id"]})


def draft_quote(job: dict) -> dict:
    """A `draft_quote` job: price one deal. Run again, it finds the quote it
    queued and stops."""
    with connection() as conn:
        card = approvals.made_by_run(
            conn, user_id=job["user_id"], run_id=job["payload"]["run_id"],
            action_type="send_quote",
        )
    if card:
        result = {**card["payload"], "approval_id": card["id"]}
    else:
        try:
            result = draft_quote_for(job["payload"]["deal_id"])
        except (Refused, NotFound) as exc:
            return _finish(job, f"No quote drafted: {exc}", tool="draft_quote")
    outcome = (
        f"Priced the deal at {result.get('currency', '')} {result.get('total')} "
        "— quote waiting for your approval"
    )
    return _finish(
        job, outcome, tool="draft_quote",
        result={k: result.get(k) for k in ("approval_id", "quote_id", "total", "currency")},
    )


def intake_message(job: dict) -> dict:
    """An `intake_message` job: sort a message from the public form, and have
    the agent answer it unless it is spam (intake.py).

    Run again, it reads the verdict saved on the run instead of asking twice,
    and goes on as an agent run does.
    """
    user_id, payload, record = job["user_id"], job["payload"], _record(job)
    thread_id = payload["trigger_ref"]
    with connection() as conn:
        steps = run_repo.events(conn, record.id, user_id=user_id)
    verdict = next((s["payload"]["triage"] for s in steps if "triage" in s["payload"]), None)
    if verdict is None:
        verdict = intake.judge(thread_id, user_id=user_id, honeypot=payload["honeypot"])
        kind = "Looks like spam" if verdict["spam"] else "Looks like a real enquiry"
        with transaction() as conn:
            hold_run(conn, user_id=user_id)
            if verdict["spam"]:
                threads.set_spam(conn, thread_id, user_id=user_id, reason=verdict["reason"])
            elif not deals.for_thread(conn, thread_id, user_id=user_id):
                deals.create(conn, user_id=user_id, thread_id=thread_id, source="intake_form")
            # With what it changed: asked again, it could go the other way.
            record.step_in(conn, f"{kind}: {verdict['reason']}", payload={"triage": verdict})
    if verdict["spam"]:
        outcome = f"Held as spam, nothing drafted: {verdict['reason']}"
        return _finish(job, outcome, tool="triage")

    with connection() as conn:
        deal_id = deals.for_thread(conn, thread_id, user_id=user_id)
    prompt = (
        f"A new inbound message just arrived on thread {thread_id} "
        f"(deal {deal_id}). Qualify the lead and draft a reply."
    )
    return agent_run(job | {"payload": payload | {"prompt": prompt}})


def agent_run(job: dict) -> dict:
    """A `run_agent` job: a message arrived, or someone asked. The orchestrator
    decides what to do, on the run the route opened.

    Run again, it goes on from the last step that was saved (steps.py): no
    model reply is paid for twice, and no tool that wrote is run again.
    """
    payload = job["payload"]
    run = run_agent(
        Trigger(
            user_id=job["user_id"],
            trigger_type=payload["trigger_type"],
            trigger_ref=payload.get("trigger_ref"),
            prompt=payload["prompt"],
        ),
        run_id=payload["run_id"],
    )
    return {"outcome": run.outcome}
