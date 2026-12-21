"""tick() -- the scheduler's worker loop.

Drains due tasks and fires `run_agent(trigger="schedule")` for each --
there is no separate code path for a scheduled run versus an inbound
message, per `run_agent()`'s own single-entry-point contract. The
orchestrator gets a prompt describing *why* the task exists and decides
what (if anything) to do using its normal tools; a scheduled run that
decides to nudge a client still goes through `draft_reply` and the
approval gate like any other run.

Two callers:
  - `tick(user_id)` -- called right after `/clock/advance`, so the demo
    control shows results for that workspace immediately.
  - `tick_all_due()` -- called on a background poll (see api.py's
    lifespan) so real-time firing works without anyone touching the
    virtual clock at all.
"""

import time
from datetime import timedelta

from psycopg import OperationalError

from .agent import Trigger, run_agent
from .clock import now as clock_now
from .db import as_service, as_user, connection
from .repo import approvals, opportunities, quotes, tasks

# Shared with the retry helper on purpose: both need to see through
# Strands' EventLoopException wrapper, and two copies of that logic is
# exactly how one of them silently rots.
from .retry import root_rate_limit_error
from .runs import manual_run
from .tools.money import chase_payment_for

# How many times a task gets requeued after a rate-limit failure before
# giving up for good. Deliberately not unbounded -- if it's still hitting
# 429s after this many tries, something structural is wrong (not just a
# transient TPM blip), and it should surface as `failed` rather than
# retry forever.
MAX_TASK_ATTEMPTS = 5

# How far a check-in is pushed back while the reply it would follow up is
# still waiting for approval.
RECHECK_DAYS = 3

TRANSIENT_RETRY_SECONDS = 2


def _thread_for_quote(quote_id: str, user_id: str) -> str | None:
    """A quote points at a deal, and the conversation lives on the deal's
    thread. Resolved here rather than carried on the task payload so a
    task written before the deal moved still finds the right thread."""
    with connection() as conn:
        return quotes.thread_of(conn, quote_id, user_id=user_id)


def _thread_for_opportunity(opportunity_id: str, user_id: str) -> str | None:
    """The conversation an approved pitch opened. Approving a pitch links
    the opportunity to a deal, and the deal to its thread; a pitch that was
    never approved has neither, because nothing went out."""
    with connection() as conn:
        return opportunities.thread_of(conn, opportunity_id, user_id=user_id)


def _has_pending_reply(thread_id: str, user_id: str) -> bool:
    with connection() as conn:
        return approvals.has_pending_reply(conn, user_id=user_id, thread_id=thread_id)


def _set_status(task: dict, status: str) -> None:
    with connection() as conn:
        tasks.set_status(conn, task["id"], user_id=task["user_id"], status=status)


def _run_payment_check(task: dict) -> dict:
    """A due payment check, run in code rather than by the orchestrator.

    There is no decision here for a model to make: chase_payment_for already
    knows every reason not to chase (paid, void, not yet due) and drafts the
    reminder otherwise. Routing it through the agent only added a way to
    fail -- a live run had the model rewrite the invoice id with look-alike
    dash characters, the lookup found nothing, and no reminder was drafted
    for an invoice that was overdue.
    """
    task_id = task["id"]
    try:
        with manual_run(
            task["user_id"], label="Payment check", trigger_ref=task_id, trigger_type="schedule"
        ) as run:
            try:
                result = chase_payment_for(task["subject_id"])
            except Exception as exc:
                # One quick retry on a database or network hiccup, so a
                # passing timeout doesn't leave an overdue invoice unchased
                # until the next tick.
                if _transient_error(exc) is None:
                    raise
                time.sleep(TRANSIENT_RETRY_SECONDS)
                result = chase_payment_for(task["subject_id"])
            if result.get("action") == "chase_drafted":
                run.outcome = (
                    f"The invoice is {result.get('days_overdue')} days overdue, so a payment "
                    "reminder was drafted for your approval."
                )
            else:
                run.outcome = f"No reminder needed: {result.get('reason')}."
            run.step(run.outcome, tool="chase_payment")
    except Exception as exc:
        return _task_failed(task, exc)

    _set_status(task, "done")
    return {
        "task_id": task_id,
        "kind": task["kind"],
        "subject_type": task["subject_type"],
        "subject_id": task["subject_id"],
        "run_id": run.id,
        "run_status": "completed",
        "outcome": run.outcome,
    }


def _run_task(task: dict) -> dict:
    task_id = task["id"]
    original_due_at = task["due_at"]

    reason = (task.get("payload") or {}).get("reason", "no reason recorded")

    if task["kind"] == "follow_up" and task["subject_type"] == "opportunity":
        # A pitch's follow-up is written when the pitch is drafted, before
        # anyone knows whether it will be approved -- and the agent has no
        # tool that reads an opportunity, so it used to look, find no
        # thread, and report the pitch unapproved even when it had gone
        # out. Resolved here instead: an approved pitch becomes a thread
        # follow-up; one that never went out has nobody to nudge, which is
        # known without spending a model call to say so.
        thread_id = _thread_for_opportunity(task["subject_id"], task["user_id"])
        if thread_id is None:
            _set_status(task, "done")
            return {
                "task_id": task_id,
                "kind": task["kind"],
                "subject_type": task["subject_type"],
                "subject_id": task["subject_id"],
                "run_id": None,
                "run_status": "skipped",
                "outcome": "The pitch was never approved, so nothing went out and there is nobody to follow up with.",
            }
        task = {**task, "subject_type": "thread", "subject_id": thread_id}

    if task["kind"] == "invoice_chase":
        return _run_payment_check(task)

    # A check-in on a conversation whose last drafted reply is still waiting
    # for approval has nothing to add: the freelancer hasn't acted yet.
    # Letting the agent run drafted a fresh reply on every check-in, so a
    # week of fast-forwarding piled up near-identical drafts. Pushed back
    # instead, without a model call, to look again later.
    if task["kind"] in ("follow_up", "quote_chase"):
        thread_id = (
            task["subject_id"]
            if task["subject_type"] == "thread"
            else _thread_for_quote(task["subject_id"], task["user_id"])
            if task["kind"] == "quote_chase"
            else None
        )
        if thread_id and _has_pending_reply(thread_id, task["user_id"]):
            with connection() as conn:
                due = clock_now(task["user_id"], conn) + timedelta(days=RECHECK_DAYS)
                tasks.defer(conn, task_id, user_id=task["user_id"], due_at=due)
            return {
                "task_id": task_id,
                "kind": task["kind"],
                "subject_type": task["subject_type"],
                "subject_id": task["subject_id"],
                "run_id": None,
                "run_status": "skipped",
                "outcome": "A drafted reply is still waiting for your approval, so no new message was drafted.",
            }

    if task["kind"] == "follow_up" and task["subject_type"] == "thread":
        # Deliberately not "decide whether the client replied" as an open
        # judgement call -- a real run confused "approved and sent" with
        # "still a draft" despite the sent message being right there in
        # get_thread's output (Groq's gpt-oss-120b, Aug 19). Giving an
        # explicit, mechanical rule on message order instead of asking
        # for free-form reasoning about our own approval lifecycle is far
        # more reliable: it only has to compare two directions, not
        # reconstruct what "approved" implies.
        prompt = (
            f"Scheduled follow-up check on thread {task['subject_type']} "
            f"{task['subject_id']}. It was scheduled because: {reason}\n\n"
            f"Call get_thread({task['subject_id']!r}) and look at the "
            "messages list, in order. Apply this rule exactly:\n"
            "- If the LAST message's direction is \"inbound\", the client "
            "already replied -- do nothing, say so, and stop.\n"
            "- If the LAST message's direction is \"outbound\", the client "
            "has gone quiet since that message -- call draft_reply on this "
            "thread to send a brief, polite check-in nudge.\n"
            "Do not reason about approval status or whether anything is "
            "\"still a draft\" -- an outbound message in get_thread's "
            "output means it was already sent. Go by message order only."
        )
    elif task["kind"] == "quote_chase":
        # Same mechanical rule as the thread follow-up, for the same
        # reason: comparing the direction of the last message is something
        # a model does reliably; reasoning about what "quoted" implies
        # about our own approval lifecycle is not.
        thread_id = _thread_for_quote(task["subject_id"], task["user_id"])
        if thread_id is None:
            prompt = (
                f"Scheduled check on quote {task['subject_id']}, but the quote or its "
                "deal no longer exists. Do nothing and say so."
            )
        else:
            prompt = (
                f"Scheduled check on a quote that was sent on thread {thread_id}. It "
                f"was scheduled because: {reason}\n\n"
                f"Call get_thread({thread_id!r}) and look at the messages list, in "
                "order. Apply this rule exactly:\n"
                "- If the LAST message's direction is \"inbound\", the client has "
                "responded to the quote -- do nothing, say so, and stop. A human "
                "records whether they accepted it.\n"
                "- If the LAST message's direction is \"outbound\", the quote has gone "
                f"unanswered -- call draft_reply({thread_id!r}) to check in once, "
                "briefly, without dropping the price or apologising for it.\n"
                "Go by message order only."
            )

    else:
        prompt = (
            f"Scheduled check-in ({task['kind']}) on {task['subject_type']} "
            f"{task['subject_id']}. It was scheduled because: {reason}\n\n"
            "Look at the current state using your tools and decide whether "
            "any action is genuinely needed right now -- if the situation "
            "already resolved itself, do nothing and say so. If it still "
            "needs a nudge, draft one."
        )

    try:
        run = run_agent(
            Trigger(
                user_id=task["user_id"],
                trigger_type="schedule",
                trigger_ref=task_id,
                prompt=prompt,
            )
        )
        # draft_reply schedules its OWN follow-up on the same
        # (kind, subject_type, subject_id) idempotency key -- so a nudge
        # this run drafted re-arms this exact task row with a new due_at
        # (an escalating check-in ladder falls out of that for free: quiet
        # thread -> nudge -> nudge reschedules another check-in -> ...).
        # If that happened, the row is already correctly 'pending' with
        # the new date; blindly stamping 'done' here would clobber that
        # reschedule. Only mark done when nothing moved the due date.
        with connection() as conn:
            tasks.finish_unless_rearmed(
                conn, task_id, user_id=task["user_id"], due_at=original_due_at
            )
        return {
            "task_id": task_id,
            "kind": task["kind"],
            "subject_type": task["subject_type"],
            "subject_id": task["subject_id"],
            "run_id": run.id,
            "run_status": run.status,
            "outcome": run.outcome,
        }
    except Exception as exc:
        return _task_failed(task, exc)


_TRANSIENT_MARKERS = ("Gateway Timeout", "'code': 502", "'code': 503", "'code': 504", "ReadError", "ConnectError", "RemoteProtocolError")


def _transient_error(exc: BaseException) -> BaseException | None:
    """A rate limit, or a database/network hiccup worth trying again.

    A live payment check once failed on a single "504 Gateway Timeout"; the
    same call succeeded two seconds later. Treated like a rate limit:
    requeued, not given up on.
    """
    rate_limit_exc = root_rate_limit_error(exc)
    if rate_limit_exc is not None:
        return rate_limit_exc
    # Connection lost, no free connection, or a transaction postgres aborted.
    if isinstance(exc, OperationalError):
        return exc
    text = f"{type(exc).__name__}: {exc}"
    return exc if any(marker in text for marker in _TRANSIENT_MARKERS) else None


def _task_failed(task: dict, exc: Exception) -> dict:
    task_id = task["id"]
    rate_limit_exc = _transient_error(exc)
    if rate_limit_exc is not None:
        # Requeue rather than fail outright -- this is the same
        # transient TPM blip that's hit repeatedly in testing, and
        # manually resetting a failed task back to 'pending' recovered
        # cleanly every time. Automating exactly that recovery is safe
        # *here* in a way it wouldn't be for the interactive
        # orchestrator call: a partially completed run could in theory
        # re-run draft_reply on retry and duplicate an approval card,
        # but nothing sends without a human clicking approve regardless
        # -- worst case is a human sees two near-identical drafts and
        # rejects one, not a duplicate send. Capped so a persistently
        # throttled account still surfaces as failed instead of
        # retrying forever.
        current_attempts = task["attempts"] + 1
        if current_attempts < MAX_TASK_ATTEMPTS:
            _set_status(task, "pending")
            return {
                "task_id": task_id,
                "kind": task["kind"],
                "requeued": True,
                "attempts": current_attempts,
                "error": str(rate_limit_exc),
            }
        _set_status(task, "failed")
        return {
            "task_id": task_id,
            "kind": task["kind"],
            "error": f"gave up after {current_attempts} attempts: {rate_limit_exc}",
        }

    _set_status(task, "failed")
    return {"task_id": task_id, "kind": task["kind"], "error": str(exc)}


def _claim(task: dict) -> bool:
    """Only one of two overlapping ticks gets a task: without this, a poll
    landing with a manual /clock/advance ran the same follow-up twice and
    produced two approval cards."""
    with connection() as conn:
        return tasks.claim(conn, task["id"], user_id=task["user_id"])


def tick(user_id: str) -> list[dict]:
    """Run every due task belonging to one user."""
    with as_user(user_id):
        with connection() as conn:
            found = tasks.due(conn, user_id=user_id)
        return [_run_task(task) for task in found if _claim(task)]


def tick_all_due(limit: int | None = None) -> list[dict]:
    """Run due tasks, for whichever user they belong to, each by that user's
    own clock (app_setting.clock_offset_seconds).

    `limit` caps how many tasks one call claims. It exists for serverless
    hosting, where a request is killed at a hard deadline: a task claimed
    and then cut off mid-run stays `running` forever, because nothing ever
    comes back to mark it done or failed. Claiming only as many as fit
    leaves the rest `pending` for the next call, which is exactly where a
    task that has not started belongs.

    Only the search spans workspaces, so only it runs as the service. Each
    task then runs as the workspace it belongs to.
    """
    with as_service(), connection() as conn:
        found = tasks.due_across_workspaces(conn)
    fired: list[dict] = []
    for task in found:
        if limit is not None and len(fired) >= limit:
            break
        with as_user(task["user_id"]):
            if _claim(task):
                fired.append(_run_task(task))
    return fired
