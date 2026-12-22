"""The transcript of an agent run, saved as it grows.

A run is a list of messages: the prompt, then a model's replies and what each
tool it asked for gave back. Each is saved before anything is done about it,
so whoever works on the run next, this worker or another, reads the list and
goes on from its end (loop.py).

A tool that writes calls `save_result` as the last thing in the transaction
that does the writing:

    with transaction() as conn:
        ...
        result = {"approval_id": approval_id, ...}
        save_result(conn, result)
    return result

The write and the answer then commit together. A worker that dies before the
commit has written nothing, and the next one runs the tool; one that dies
after it has left the answer, and the next one reads it. A tool that only
reads needs none of this: the loop saves what it returns, and reading twice
does no harm.

Every save holds the job's lease until it commits (`jobs.hold`). So a worker
that lost its lease but is still going cannot add a step, or commit a tool's
writes, once another has the run. See docs/adr/0012-agent-loop.md.
"""

import json
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

from .context import current_job, next_event_seq, read_email
from .db import Conn, connection
from .repo import jobs, runs
from .repo import steps as step_repo


class LostRun(RuntimeError):
    """This worker's lease on the run's job ran out, and the run is no longer
    its to work on. Nothing in the transaction that found out is saved."""


def hold_run(conn: Conn, *, user_id: str) -> None:
    """Keep the run ours until the transaction ends, or raise `LostRun`."""
    job = current_job()
    if job and not jobs.hold(conn, job[0], user_id=user_id, fence=job[1]):
        raise LostRun("another worker has taken this run over")


class Steps:
    """One run's messages: what is saved, and the only way to add to it."""

    def __init__(self, run_id: str, user_id: str, rows: list[dict] | None = None):
        self.run_id = run_id
        self.user_id = user_id
        self.messages: list[dict] = [row["message"] for row in rows or []]
        #: What the model's replies so far have used, in and out.
        self.tokens: int = sum(row["tokens"] for row in rows or [])

    @classmethod
    def load(cls, run_id: str, user_id: str) -> Steps:
        with connection() as conn:
            return cls(run_id, user_id, step_repo.of_run(conn, run_id, user_id=user_id))

    def save(self, conn: Conn, message: dict, *, tokens: int = 0) -> None:
        """Save the next message in the caller's transaction. Call `saved`
        once that has committed."""
        hold_run(conn, user_id=self.user_id)
        job = current_job()
        if not step_repo.add(
            conn, self.run_id, user_id=self.user_id, step=len(self.messages),
            job_id=job[0] if job else None, message=message, tokens=tokens,
        ):
            raise LostRun(f"step {len(self.messages)} of this run was taken by another worker")
        if read_email():
            # With the step that holds it, so whoever carries the run on knows.
            runs.mark_read_email(conn, self.run_id, user_id=self.user_id)

    def saved(self, message: dict, *, tokens: int = 0) -> None:
        self.messages.append(message)
        self.tokens += tokens


class Call:
    """A tool call being answered."""

    def __init__(self, steps: Steps, call_id: str, tool_name: str):
        self.steps = steps
        self.id = call_id
        self.tool_name = tool_name
        self.started = time.monotonic()
        #: The answer, once it has been saved. If its transaction then failed
        #: to commit, the tool raises.
        self.message: dict | None = None

    def answer(self, conn: Conn, content: str, *, error: bool = False) -> None:
        message = {"role": "tool", "tool_call_id": self.id, "content": content}
        self.steps.save(conn, message)
        runs.log_event(
            conn, run_id=self.steps.run_id, user_id=self.steps.user_id,
            seq=next_event_seq() or 0, kind="tool_result", tool_name=self.tool_name,
            payload={"status": "error" if error else "success"},
            rationale=content.removeprefix("Error: ") if error else None,
            latency_ms=int((time.monotonic() - self.started) * 1000),
            input_tokens=None, output_tokens=None, cost_usd=None,
        )
        self.message = message


_call: ContextVar[Call | None] = ContextVar("clockwork_tool_call", default=None)


@contextmanager
def answering(call: Call) -> Iterator[None]:
    token = _call.set(call)
    try:
        yield
    finally:
        _call.reset(token)


def as_content(result: Any) -> str:
    return json.dumps(result, ensure_ascii=False, default=str)


def save_result(conn: Conn, result: dict) -> None:
    """Save what a tool is about to return, in the transaction of its writes.
    Does nothing when no agent asked: a button uses the same code."""
    call = _call.get()
    if call is not None:
        call.answer(conn, as_content(result))
