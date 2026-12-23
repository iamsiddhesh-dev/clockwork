"""Per-run context (current user_id, run_id) made available to tool
functions without threading them through every tool signature.

`run_agent()` sets these via `run_context(...)` before starting the loop;
every tool reads them back with `current_user_id()` / `current_run_id()`.
Contextvars rather than globals so concurrent runs (different users, or
the scheduler firing many runs at once) never bleed into each other.
"""

import itertools
from contextlib import contextmanager
from contextvars import ContextVar

from .db import as_user

_user_id: ContextVar[str | None] = ContextVar("clockwork_user_id", default=None)
_run_id: ContextVar[str | None] = ContextVar("clockwork_run_id", default=None)
#: The job being worked on, if any, and which attempt at it this is: the runs
#: it starts name it, and only its current attempt may add to their steps.
_job: ContextVar[tuple[str, int] | None] = ContextVar("clockwork_job", default=None)

#: The http request this work came from: for a job, the one that queued it.
_request_id: ContextVar[str | None] = ContextVar("clockwork_request_id", default=None)

# Numbers the events of the run being worked on. The worker starts each
# attempt's from its own thousand; a manual run (runs.py) counts from 1.
_event_seq: ContextVar["itertools.count[int] | None"] = ContextVar(
    "clockwork_event_seq", default=None
)


@contextmanager
def event_sequence(start: int = 1):
    """Number the events written inside this block 1, 2, 3, ..., or from `start`."""
    token = _event_seq.set(itertools.count(start))
    try:
        yield
    finally:
        _event_seq.reset(token)


def next_event_seq() -> int | None:
    """The next event number, or None when nothing is counting."""
    counter = _event_seq.get()
    return next(counter) if counter is not None else None


@contextmanager
def run_context(*, user_id: str, run_id: str | None):
    # run_id is optional: work triggered directly by the user (syncing
    # sources, scoring a batch) needs the user context so tools and the
    # ledger work, but isn't an agent_run and has nothing to attribute to.
    # The database blocks inside run as this workspace too, whoever started
    # the run: a request, the scheduler, the public intake form.
    user_token = _user_id.set(user_id)
    run_token = _run_id.set(run_id)
    email_token = _read_email.set(_read_email.get())
    try:
        with as_user(user_id):
            yield
    finally:
        _user_id.reset(user_token)
        _run_id.reset(run_token)
        _read_email.reset(email_token)


def current_user_id() -> str:
    user_id = _user_id.get()
    if user_id is None:
        raise RuntimeError("No Clockwork run context set -- call this from within run_agent().")
    return user_id


def current_run_id() -> str | None:
    return _run_id.get()


@contextmanager
def job_context(job_id: str, attempt: int):
    """Runs started inside this block record that this job started them."""
    token = _job.set((job_id, attempt))
    try:
        yield
    finally:
        _job.reset(token)


def current_job() -> tuple[str, int] | None:
    """The job's id and the attempt number it was leased with."""
    return _job.get()


#: Whether the work being done has read a client's own words: an email, or a
#: message from the intake form. From then on only models that do not train on
#: what they are sent may be asked (llm/router.py): Google forbids Gmail data
#: being used to train a general model, and Gemini's free tier asks not to be
#: sent personal information.
_read_email: ContextVar[bool] = ContextVar("clockwork_read_email", default=False)


def note_email() -> None:
    """A client's own words are now among what this work knows. Lasts until the
    enclosing `run_context` ends."""
    _read_email.set(True)


def read_email() -> bool:
    return _read_email.get()


#: Whose allowance the work being done may eat into (llm/capacity.py):
#: "waiting" a person on a screen, "scheduled" a check-in, "batch" bulk work.
_spending: ContextVar[str] = ContextVar("clockwork_spending", default="waiting")


@contextmanager
def spending(work: str):
    token = _spending.set(work)
    try:
        yield
    finally:
        _spending.reset(token)


def current_spending() -> str:
    return _spending.get()


def current_job_id() -> str | None:
    job = _job.get()
    return job[0] if job else None


@contextmanager
def request_context(request_id: str | None):
    token = _request_id.set(request_id)
    try:
        yield
    finally:
        _request_id.reset(token)


def current_request_id() -> str | None:
    return _request_id.get()


def current_ids() -> dict[str, str]:
    """The request, run and job ids in hand, for logs and error reports."""
    ids = {"request_id": _request_id.get(), "run_id": _run_id.get(), "job_id": current_job_id()}
    return {name: value for name, value in ids.items() if value}
