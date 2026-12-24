"""What a scheduled task does when it comes due.

A task (`repo/tasks.py`) records what should happen and when. When it comes
due, db/017's `promote_due_tasks` hands it to a job, and the worker
(worker.py) calls `run_task_job` for it. A scheduled run goes through
`run_agent(trigger="schedule")` like any inbound message -- there is no
separate code path -- and a run that decides to nudge a client still goes
through `draft_reply` and the approval gate.

Safe to run again, as every job must be (worker.py): a job names the task
and the due date it was queued for, and does nothing once the task has
moved on. A check-in whose agent run was begun by an earlier attempt goes on
with that run, whatever has become of the task since: the reply it drafted
moved the task to a later date itself. A payment check that drafted a reminder
finds it waiting for approval and drafts no second one.
"""

from datetime import timedelta

from .agent import AgentRun, Trigger, resume_run, run_agent
from .clock import now as clock_now
from .db import connection
from .repo import approvals, deals, opportunities, quotes, steps, tasks
from .runs import manual_run
from .tools.money import chase_payment_for

# How far a check-in is pushed back while the reply it would follow up is
# still waiting for approval.
RECHECK_DAYS = 3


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


def _conversation_of(task: dict) -> str | None:
    """The thread a check-in is about, if it is about one."""
    subject, user_id = task["subject_id"], task["user_id"]
    if task["subject_type"] == "thread":
        return subject
    if task["subject_type"] == "quote":
        return _thread_for_quote(subject, user_id)
    if task["subject_type"] == "deal":
        with connection() as conn:
            deal = deals.get(conn, subject, user_id=user_id)
        return str(deal["thread_id"]) if deal else None
    return None


def _has_pending_reply(thread_id: str, user_id: str) -> bool:
    with connection() as conn:
        return approvals.has_pending_reply(conn, user_id=user_id, thread_id=thread_id)


def _finish(task: dict) -> None:
    """Done, unless something re-armed the task while it ran (the executor
    arming the next payment check when a reminder is approved, say)."""
    with connection() as conn:
        tasks.finish_unless_rearmed(
            conn, task["id"], user_id=task["user_id"], due_at=task["due_at"]
        )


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
    with manual_run(
        task["user_id"], label="Payment check", trigger_ref=task_id, trigger_type="schedule"
    ) as run:
        result = chase_payment_for(task["subject_id"])
        if result.get("action") == "chase_drafted":
            run.outcome = (
                f"The invoice is {result.get('days_overdue')} days overdue, so a payment "
                "reminder was drafted for your approval."
            )
        else:
            run.outcome = f"No reminder needed: {result.get('reason')}."
        run.step(run.outcome, tool="chase_payment")

    _finish(task)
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
            _finish(task)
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

    if task["kind"] == "quote_chase":
        # Answering a quote cancels its check-in, but not one already handed to
        # a job, and that can wait hours for a model.
        with connection() as conn:
            status = quotes.status_of(conn, task["subject_id"], user_id=task["user_id"])
        if status != "sent":
            _finish(task)
            return {
                "task_id": task_id,
                "kind": task["kind"],
                "subject_type": task["subject_type"],
                "subject_id": task["subject_id"],
                "run_id": None,
                "run_status": "skipped",
                "outcome": f"The quote is {status}, so there is nothing to ask about."
                if status else "The quote no longer exists.",
            }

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
                tasks.defer(
                    conn, task_id, user_id=task["user_id"], due_at=task["due_at"], until=due
                )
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

    run = run_agent(
        Trigger(
            user_id=task["user_id"],
            trigger_type="schedule",
            trigger_ref=task_id,
            prompt=prompt,
            thread_id=_conversation_of(task),
        )
    )
    return _finish_run(task, run)


def _finish_run(task: dict, run: AgentRun) -> dict:
    # draft_reply schedules its OWN follow-up on the same
    # (kind, subject_type, subject_id) idempotency key -- so a nudge
    # this run drafted re-arms this exact task row with a new due_at
    # (an escalating check-in ladder falls out of that for free: quiet
    # thread -> nudge -> nudge reschedules another check-in -> ...).
    # If that happened, the row is already correctly 'pending' with
    # the new date; blindly stamping 'done' here would clobber that
    # reschedule. Only mark done when nothing moved the due date.
    _finish(task)
    return {
        "task_id": task["id"],
        "kind": task["kind"],
        "subject_type": task["subject_type"],
        "subject_id": task["subject_id"],
        "run_id": run.id,
        "run_status": run.status,
        "outcome": run.outcome,
    }


def run_task_job(job: dict) -> dict:
    """A `scheduled_run` or `payment_check` job: the task it was queued for,
    if the task is still waiting on that firing. A failure is raised for the
    worker to retry or give up on; the task stays `running` meanwhile, and
    the job records what went wrong."""
    payload, user_id = job["payload"], job["user_id"]
    with connection() as conn:
        begun = steps.run_begun_by(conn, job["id"], user_id=user_id)
        task = tasks.firing(conn, payload["task_id"], user_id=user_id, due_at=payload["due_at"])
        if begun and task is None:
            task = tasks.get(conn, payload["task_id"], user_id=user_id)
    if begun and task:
        return _finish_run(task | {"due_at": payload["due_at"]}, resume_run(begun, user_id=user_id))
    if task is None:
        return {
            "task_id": payload["task_id"],
            "run_id": None,
            "run_status": "skipped",
            "outcome": "The task was moved, cancelled or finished after this job was queued.",
        }
    return _run_task(task)
