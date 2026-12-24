"""Runs for work a person starts with a button.

`run_agent()` records a run whenever the orchestrator decides what to do --
a client message arrives, or a scheduled check-in fires. But most of what
someone actually does in the product is direct: fetching leads, Score fit,
Draft a pitch, Draft quote, Raise invoice, Chase now, and every approval.
Those call the same tools and the same models, and used to open no run at all
-- so a whole onboarding made twenty-odd model calls and left the activity
pages completely empty. From the outside, the agent looked like it had done
nothing.

`manual_run` gives that work the same audit trail: an `agent_run` row with
trigger `manual`, the model calls it makes (written by the ledger), a step
for each thing it decided, and a terminal status with the real total cost.

Two more ways to the same record: `queue_run` opens a run that a job will
carry on after the request has answered, and `record_step` writes a step in
the caller's own transaction, for work that is one.
"""

import logging
from contextlib import contextmanager
from typing import Any, Iterator
from uuid import uuid4

from .audit import log_event
from .context import (
    current_job_id,
    current_request_id,
    current_run_id,
    current_user_id,
    event_sequence,
    next_event_seq,
    run_context,
)
from .db import Conn, connection
from .repo import jobs, runs

logger = logging.getLogger("clockwork.runs")


class RunRecord:
    """Handle for the run in progress: write steps, set the outcome."""

    def __init__(self, run_id: str, user_id: str):
        self.id = run_id
        self.user_id = user_id
        #: One line shown on the Runs list. Defaults to the run's label.
        self.outcome: str | None = None

    def step(self, text: str, *, tool: str | None = None, payload: dict | None = None) -> None:
        """Record something this run did, in order, in the trace."""
        with connection() as conn:
            self.step_in(conn, text, tool=tool, payload=payload)

    def step_in(
        self, conn: Conn, text: str, *, tool: str | None = None, payload: dict | None = None
    ) -> None:
        """The same, in the transaction that did it."""
        record_step(
            conn, self.id, user_id=self.user_id, seq=next_event_seq() or 0, text=text, tool=tool,
            payload=payload,
        )


def note(text: str, *, tool: str | None = None) -> None:
    """A step on the run being worked on, for code that was not handed it.
    Nothing when there is no run."""
    run_id = current_run_id()
    if run_id is None:
        return
    log_event(
        run_id=run_id, user_id=current_user_id(), seq=next_event_seq() or 0,
        kind="decision", tool_name=tool, rationale=text,
    )


def _error_text(exc: BaseException) -> str:
    # HTTPException carries its message on `.detail`; str() of it is just
    # the status code, which says nothing in a trace.
    detail = getattr(exc, "detail", None)
    return str(detail) if detail else f"{type(exc).__name__}: {exc}"


@contextmanager
def manual_run(
    user_id: str,
    *,
    label: str,
    trigger_ref: str | None = None,
    trigger_type: str = "manual",
) -> Iterator[RunRecord]:
    """Record everything inside this block as one run, started by a person.

    A failure still ends the run -- marked `failed` with the reason -- and
    is re-raised, so the audit trail always reaches a terminal status and
    the caller still sees the error. Same contract as `run_agent()`.
    """
    with connection() as conn:
        run_id = runs.start(
            conn,
            user_id=user_id,
            trigger_type=trigger_type,
            trigger_ref=trigger_ref,
            job_id=current_job_id(),
        )

    record = RunRecord(run_id, user_id)
    with event_sequence(), run_context(user_id=user_id, run_id=run_id):
        try:
            yield record
        except BaseException as exc:
            error = _error_text(exc)
            try:
                log_event(
                    run_id=run_id,
                    user_id=user_id,
                    seq=next_event_seq() or 0,
                    kind="error",
                    rationale=error,
                )
                with connection() as conn:
                    runs.fail(conn, run_id, user_id=user_id, error=error, outcome=label)
            except Exception:
                pass  # never let bookkeeping hide the original failure
            raise

    with connection() as conn:
        runs.complete(conn, run_id, user_id=user_id, outcome=record.outcome or label)


def record_step(
    conn: Conn, run_id: str, *, user_id: str, seq: int, text: str,
    tool: str | None = None, payload: dict | None = None, kind: str = "decision",
) -> None:
    runs.log_event(
        conn, user_id=user_id, run_id=run_id, seq=seq, kind=kind, tool_name=tool,
        payload=payload or {}, rationale=text,
        latency_ms=None, input_tokens=None, output_tokens=None, cost_usd=None,
    )


def queue_run(
    conn: Conn,
    *,
    user_id: str,
    kind: str,
    label: str,
    trigger_ref: str | None,
    payload: dict[str, Any],
    trigger_type: str = "manual",
    idempotency_key: str | None = None,
    priority: int = jobs.SOMEONE_IS_WAITING,
    run_in_seconds: float = 0,
) -> str:
    """Open a run and queue the job that will carry it on, in the caller's
    transaction. Returns the run's id, which the screen follows.

    The job names the run (`payload.run_id`), so every attempt writes to the
    one the screen is watching, and the worker closes it with the job.
    """
    run_id = str(uuid4())
    # Kept on the job, so what it logs later can be traced to who asked.
    if request_id := current_request_id():
        payload = {**payload, "request_id": request_id}
    job_id = jobs.enqueue(
        conn, user_id=user_id, kind=kind, payload={**payload, "run_id": run_id},
        priority=priority, idempotency_key=idempotency_key, run_in_seconds=run_in_seconds,
    )
    if job_id is None:
        raise RuntimeError(f"job {idempotency_key} was already queued")
    logger.info("queued a job", extra={"kind": kind, "job_id": job_id, "run_id": run_id})
    return runs.start(
        conn, user_id=user_id, trigger_type=trigger_type, trigger_ref=trigger_ref,
        run_id=run_id, job_id=job_id, outcome=label,
    )


def hand_on(
    conn: Conn, run_id: str, *, user_id: str, kind: str, payload: dict[str, Any],
    idempotency_key: str,
) -> None:
    """Queue the job that carries this run on after the one working on it now,
    which answers `handed_on` so that the worker leaves the run open."""
    if request_id := current_request_id():
        payload = {**payload, "request_id": request_id}
    job_id = jobs.enqueue(
        conn, user_id=user_id, kind=kind, payload={**payload, "run_id": run_id},
        priority=jobs.SOMEONE_IS_WAITING, idempotency_key=idempotency_key,
    )
    if job_id is None:
        raise RuntimeError(f"job {idempotency_key} was already queued")
    runs.hand_on(conn, run_id, user_id=user_id, job_id=job_id)


def reply_prompt(thread_id: str, deal_id: str | None, *, how: str = "") -> str:
    """What the agent is asked when a client answers. `how`: " by email". In
    one place, so that the evals ask exactly what the app asks."""
    said = f"The client just replied{how} on thread {thread_id}"
    if not deal_id:  # nothing to price a quote against
        return f"{said}. Read the whole conversation, qualify the lead, and draft a reply."
    return (
        f"{said} (deal {deal_id}). Read the whole conversation and qualify the lead. "
        "If they ask what it will cost and the conversation already says what the work is, "
        "draft a quote. Otherwise draft a reply."
    )


def queue_conversation_run(conn: Conn, *, user_id: str, thread_id: str, prompt: str) -> str:
    """Queue the agent to answer a client's message. The run is limited to
    that conversation (tools/conversation.py): the client wrote what it reads."""
    run_id = queue_run(
        conn, user_id=user_id, kind="run_agent", label="Reading a message",
        trigger_type="message", trigger_ref=thread_id,
        payload={"trigger_type": "message", "trigger_ref": thread_id, "prompt": prompt},
    )
    runs.limit_to_thread(conn, run_id, thread_id, user_id=user_id)
    return run_id


def queue_intake_run(conn: Conn, *, user_id: str, thread_id: str, honeypot: bool) -> str:
    """Queue a message from the public form to be sorted, and answered if it is
    not spam (requested.intake_message). Anyone can post there, so it goes
    behind whatever a signed-in person is waiting for."""
    run_id = queue_run(
        conn, user_id=user_id, kind="intake_message", label="Reading a message",
        trigger_type="message", trigger_ref=thread_id, priority=jobs.BACKGROUND,
        payload={"trigger_type": "message", "trigger_ref": thread_id, "honeypot": honeypot},
    )
    runs.limit_to_thread(conn, run_id, thread_id, user_id=user_id)
    return run_id


def record_failure(user_id: str, *, label: str, trigger_ref: str, error: BaseException) -> None:
    """A run for work whose transaction was rolled back, taking its own run
    with it: the attempt still belongs in the trace."""
    text = _error_text(error)
    with connection() as conn:
        run_id = runs.start(
            conn, user_id=user_id, trigger_type="manual", trigger_ref=trigger_ref, outcome=label
        )
        record_step(conn, run_id, user_id=user_id, seq=1, text=text, kind="error")
        runs.fail(conn, run_id, user_id=user_id, error=text)
