"""The worker: takes jobs off the queue (db/017_jobs.sql) and runs them.

One `drain(time_budget_s)`, three ways in:

- `POST /internal/worker/drain` (api.py), for serverless hosting, where no
  process lives between requests. pg_cron on the hosted database calls it
  every minute in which there is work (infra/supabase/worker-cron.sql); a
  GitHub Action calls it less often, as a backup.
- `python -m clockwork.worker`, a long-running process (compose's `worker`
  service). It drains, then sleeps until a NOTIFY says a job was queued or
  its poll interval passes, whichever is first.
  `WORKER_LANES` lanes drain side by side: one takes only jobs a person is
  waiting for, so a click never queues behind a minute-long run, and the
  others take any.
- `/clock/advance`, which drains one workspace inside the request so the
  demo shows what fired.

A drain first does the upkeep (frees leases whose worker died, turns due
tasks into jobs, forgets old finished jobs, reads how long each kind takes),
then leases one job at a time and runs it as the workspace it belongs to,
while a thread renews the lease. It only leases a kind whose recent p95
duration fits in what is left of its budget, so a serverless drain stops
before the platform kills it mid-job.

A job that raises is retried only when the failure is a passing one (a rate
limit, a timeout, a dropped connection), after an exponential backoff with
jitter, and up to the job's `max_attempts`. Anything else, and the last
attempt, goes to the dead letter list, where a person can retry it.

Delivery is at least once: a worker that dies mid-job leaves its effects so
far, and the job is run again. So every kind must be safe to run again, which
each handler says how it is. An agent run goes on from its last saved step
(steps.py); the rest start from the top. See docs/adr/0008-job-queue.md.

A job that found no model with room is not spending an attempt: it waits
for as long as the providers say and goes again, for up to `DEFER_FOR`. So
does a letter once the mailbox has sent its day's worth (delivery.py). Each
kind also says whose share of a day's allowance it may eat into
(llm/capacity.py). See docs/adr/0013-when-capacity-runs-low.md.

A job queued by a route names the run the screen is following
(`payload.run_id`, from `runs.queue_run`). Every attempt writes to that run.
It closes in the transaction that closes the job, so the two always agree and
a worker that lost its lease can close neither; while the job still has
attempts left, the run stays open and says when it will be tried again.
"""

from __future__ import annotations

import logging
import math
import os
import random
import signal
import socket
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterator

import psycopg

from . import decisions, delivery, demo_limit, inbox, intake, logs, reporting, requested
from .config import settings
from .context import (
    event_sequence,
    job_context,
    next_event_seq,
    request_context,
    run_context,
    spending,
)
from .db import Conn, as_service, as_user, close_pool, connection, listen, transaction
from .ledger import CACHE_DAYS
from .repo import accounts, idempotency, jobs, llm_cache, ops, runs, steps
from .repo import llm as llm_repo
from .retry import TryLater, root_rate_limit_error, transient_error
from .runs import record_step
from .scheduler import run_task_job
from .tools.approvals import Refused

logger = logging.getLogger("clockwork.worker")

#: How long a lease lasts unless renewed. Also how long a dead worker's job
#: waits before someone else takes it.
LEASE_SECONDS = 30.0
#: Renewed this often, so two renewals in a row can fail before it runs out.
RENEW_EVERY_SECONDS = 10.0
#: The long-running worker drains at least this often with no NOTIFY.
POLL_SECONDS = 30.0
#: Backoff after a passing failure: 10s, 20s, 40s ... up to 15 minutes,
#: each with jitter.
BACKOFF_BASE_SECONDS = 10.0
BACKOFF_CAP_SECONDS = 900.0
#: How long after it was queued a job may go on waiting for a model without
#: spending attempts. Two days see every daily allowance start again; past
#: that something else is wrong.
DEFER_FOR = timedelta(hours=48)
#: Successful runs of a kind before its measured p95 replaces the guess.
MIN_SAMPLES = 5
#: The p95 is taken over this many of the kind's latest successful runs.
SAMPLE_RUNS = 100
#: Succeeded jobs are deleted after this long. Dead ones stay until retried.
KEEP_SUCCEEDED_DAYS = 14
#: A demo workspace nobody has opened for this long is deleted (docs/adr/0028).
#: The privacy page and the settings screen say the same number.
KEEP_IDLE_DEMO_DAYS = 30
#: Attempts a dead job gets when a person retries it.
RETRY_ATTEMPTS = 3
#: The channel db/017's trigger notifies.
CHANNEL = "clockwork_job"
#: Each attempt numbers its run's events from its own thousand, so a later
#: attempt's always sort after an earlier one's (and the route's own, below).
EVENTS_PER_ATTEMPT = 1000


@dataclass(frozen=True)
class Kind:
    run: Callable[[dict], dict]
    #: Assumed p95 duration until enough runs have been recorded.
    expect_seconds: float
    #: The longest a run keeps its lease. A run still going after this
    #: stops renewing, its lease runs out, and the job is taken over; the
    #: stuck run can then no longer close it.
    timeout_seconds: float
    #: Called in the transaction that makes the job dead, to record that on
    #: whatever else was waiting for it.
    gave_up: Callable[[Conn, dict, str], None] | None = None
    #: Whose share of a day's model allowance it may use (llm/capacity.py).
    #: Most jobs were asked for by someone watching.
    spends: str = "waiting"


KINDS: dict[str, Kind] = {
    # An agent run: several model calls and tools. Under Vercel's 300s.
    "scheduled_run": Kind(
        run_task_job, expect_seconds=60, timeout_seconds=280, spends="scheduled"
    ),
    # One model call and a few reads.
    "payment_check": Kind(
        run_task_job, expect_seconds=20, timeout_seconds=120, spends="scheduled"
    ),
    # The same work, asked for with "Chase now".
    "chase_invoice": Kind(requested.chase_invoice, expect_seconds=20, timeout_seconds=120),
    # The other buttons. Three job boards, then links checked a host at a time.
    "sync_sources": Kind(requested.sync_sources, expect_seconds=20, timeout_seconds=200),
    "verify_links": Kind(requested.verify_links, expect_seconds=40, timeout_seconds=240),
    # A model call per five postings, with a pause between them.
    "score_opportunities": Kind(
        requested.score_opportunities, expect_seconds=60, timeout_seconds=280, spends="batch"
    ),
    "import_profile": Kind(requested.import_profile, expect_seconds=20, timeout_seconds=180),
    "draft_pitch": Kind(requested.draft_pitch, expect_seconds=20, timeout_seconds=120),
    "draft_quote": Kind(requested.draft_quote, expect_seconds=20, timeout_seconds=120),
    # A stranger's message from the public form: sorted, then answered unless
    # it is spam. Nobody signed in asked for it.
    "intake_message": Kind(
        requested.intake_message, expect_seconds=60, timeout_seconds=280, spends="scheduled"
    ),
    # A message to answer: the same size of work as a scheduled run.
    "run_agent": Kind(requested.agent_run, expect_seconds=60, timeout_seconds=280),
    # One transaction: what a card says, once its hold is over.
    "carry_out": Kind(
        decisions.carry_out, expect_seconds=2, timeout_seconds=60, gave_up=decisions.gave_up
    ),
    # A few short transactions around half a dozen calls to Gmail, which stop
    # being made after gmail.SESSION_SECONDS.
    "deliver_letter": Kind(
        delivery.deliver, expect_seconds=10, timeout_seconds=120, gave_up=delivery.gave_up
    ),
    # Reads a mailbox for answers, under gmail.SESSION_SECONDS too.
    "check_mail": Kind(inbox.check, expect_seconds=10, timeout_seconds=120),
}


@dataclass
class Drained:
    ran: list[dict] = field(default_factory=list)
    reaped: int = 0
    promoted: int = 0


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def backoff_seconds(attempt: int, *, at_least: float = 0.0, rng: Callable[[], float] = random.random) -> float:
    """How long to wait before attempt `attempt + 1`.

    Exponential, with "equal jitter": half the step is fixed and half random,
    so jobs that failed together (one rate limit hitting every run) do not
    all come back at the same moment, and none comes back at once. Never
    less than `at_least`, which is what a provider asked for.
    """
    step = min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * 2 ** max(0, attempt - 1))
    return max(at_least, step / 2 + rng() * step / 2)


def _error_text(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:2000]


class _Lease:
    """Renews a job's lease on a thread of its own while the job runs."""

    def __init__(self, job: dict, timeout_seconds: float):
        self.job = job
        self.lost = threading.Event()
        self._done = threading.Event()
        self._deadline = time.monotonic() + timeout_seconds
        self._thread = threading.Thread(target=self._renew, name=f"lease-{job['id']}", daemon=True)

    def __enter__(self) -> _Lease:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._done.set()
        self._thread.join()

    def _renew(self) -> None:
        job = self.job
        while not self._done.wait(RENEW_EVERY_SECONDS):
            if time.monotonic() >= self._deadline:
                logger.warning(
                    "job %s ran past its timeout; letting its lease run out", job["id"],
                    extra={"job_id": job["id"]},
                )
                return
            try:
                # A new thread starts with no database scope of its own.
                with as_user(job["user_id"]), connection() as conn:
                    held = jobs.renew(
                        conn, job["id"], user_id=job["user_id"],
                        fence=job["attempts"], lease_seconds=LEASE_SECONDS,
                    )
            except Exception:
                logger.exception(
                    "could not renew the lease on job %s; trying again", job["id"],
                    extra={"job_id": job["id"]},
                )
                continue
            if not held:
                logger.warning(
                    "job %s: lease lost to another worker", job["id"], extra={"job_id": job["id"]}
                )
                self.lost.set()
                return


@contextmanager
def _run_of(job: dict) -> Iterator[str | None]:
    """The run this job carries on, if a route opened one for it: model calls
    and steps inside are recorded on it."""
    run_id = job["payload"].get("run_id")
    with event_sequence(job["attempts"] * EVENTS_PER_ATTEMPT):
        if run_id is None:
            yield None
            return
        with run_context(user_id=job["user_id"], run_id=run_id):
            yield run_id


def _gave_up(conn: Conn, job: dict, error: str) -> None:
    kind = KINDS.get(job["kind"])
    if kind and kind.gave_up:
        kind.gave_up(conn, job, error)


def _record_failure(conn: Conn, job: dict, run_id: str, error: str, retry_in: float | None) -> None:
    """On the run being followed: why this attempt failed, and what is next."""
    text = f"{error} — trying again in {retry_in:.0f}s" if retry_in is not None else error
    record_step(
        conn, run_id, user_id=job["user_id"], seq=next_event_seq() or 0, text=text, kind="error"
    )
    if retry_in is None:
        runs.fail(conn, run_id, user_id=job["user_id"], error=error)


def _span(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:.0f} seconds"
    if seconds < 90 * 60:
        return f"{seconds / 60:.0f} minutes"
    return f"{seconds / 3600:.0f} hours"


def _record_deferral(
    conn: Conn, job: dict, run_id: str | None, why: str, retry_in: float,
    passed_over: tuple[str, ...] = (),
) -> None:
    """On the run: what it is waiting for, and for about how long."""
    if run_id is None:
        # A run the job opened itself (a check-in) was closed as failed on the
        # way out. It has not failed: the next attempt carries it on.
        run_id = steps.run_begun_by(conn, job["id"], user_id=job["user_id"])
        if run_id is None:
            return
        runs.reopen(conn, run_id, user_id=job["user_id"])
    waiting = f"{why} This carries on by itself in about {_span(retry_in)}."
    tried = f" Tried: {'; '.join(passed_over)}." if passed_over else ""
    record_step(
        conn, run_id, user_id=job["user_id"], seq=next_event_seq() or 0,
        text=waiting + tried, payload={"waiting": waiting},
    )


def run_one(job: dict) -> dict:
    """Run a leased job and close it. Returns what happened, for the caller."""
    kind = KINDS[job["kind"]]
    user_id, fence = job["user_id"], job["attempts"]
    report = {"job_id": job["id"], "job_kind": job["kind"], "attempt": fence}
    started = time.monotonic()
    # The request that queued it, and not the one that happens to be draining.
    asked_by = job["payload"].get("request_id")
    with as_user(user_id), request_context(asked_by), job_context(job["id"], fence), \
            _run_of(job) as run_id, spending(kind.spends), _Lease(job, kind.timeout_seconds):
        try:
            result = kind.run(job)
        except Exception as exc:
            error = _error_text(exc)
            passing = transient_error(exc)
            delay, limited, deferred = None, None, False
            why = "No model has room right now."
            if passing is not None:
                limited = root_rate_limit_error(passing)
                named = limited or (passing if isinstance(passing, TryLater) else None)
                delay = backoff_seconds(fence, at_least=named.retry_after if named else 0.0)
                # A limit that names its own end is waited out, however long
                # the queue behind it. A model's may be a sign of worse.
                deferred = isinstance(passing, TryLater) and passing.free
                if deferred:
                    why = str(passing)
                deferred = deferred or (
                    limited is not None
                    and datetime.now(timezone.utc) - datetime.fromisoformat(job["created_at"]) < DEFER_FOR
                )
            with transaction() as conn:
                status = jobs.fail(
                    conn, job["id"], user_id=user_id, fence=fence,
                    error=error, retry_in_seconds=delay, spends_attempt=not deferred,
                )
                if delay and deferred and status == "queued":
                    _record_deferral(
                        conn, job, run_id, why, delay, limited.passed_over if limited else ()
                    )
                elif run_id and status:
                    _record_failure(conn, job, run_id, error, delay if status == "queued" else None)
                if status == "dead":
                    _gave_up(conn, job, error)
            # A job that gave up is an error to report, with where it broke.
            # A demo out of requests is the limit doing its job, not one.
            # Nor is a letter the rules turned away, which its card explains.
            report_it = status == "dead" and not isinstance(
                exc, (demo_limit.DemoLimitReached, Refused)
            )
            logger.log(
                logging.ERROR if report_it else logging.WARNING,
                "job %s (%s) attempt %d failed, now %s: %s",
                job["id"], job["kind"], fence, status, error,
                exc_info=exc if report_it else None,
            )
            return report | {
                "status": status or "lost",
                "error": error,
                "retry_in_seconds": round(delay, 1) if status == "queued" and delay else None,
            }
        with transaction() as conn:
            held = jobs.succeed(conn, job["id"], user_id=user_id, fence=fence)
            # Unless another job goes on with the run from here.
            if held and run_id and not result.get("handed_on"):
                runs.complete(conn, run_id, user_id=user_id, outcome=result.get("outcome"))
        seconds = round(time.monotonic() - started, 3)
        if held:
            logger.info(
                "job finished",
                extra={"kind": job["kind"], "attempt": fence, "seconds": seconds},
            )
        else:
            logger.warning(
                "job %s finished after its lease was lost; its result was not recorded", job["id"]
            )
    return result | report | {"status": "succeeded" if held else "lost", "seconds": seconds}


def _reap(conn: Conn) -> list[dict]:
    """In a transaction: a job made dead here has the same said about it as
    one that failed."""
    reaped = jobs.reap(conn)
    for job in reaped:
        if job["status"] == "dead":
            _gave_up(conn, job, jobs.LEASE_EXPIRED)
    return reaped


def _count_expired(reaped: list[dict]) -> None:
    """For the ops page: a later attempt writes over the job's own record of
    it. As the service, because the counts are nobody's rows."""
    if not reaped:
        return
    with as_service(), connection() as conn:
        for job in reaped:
            ops.tally(conn, name="job.lease_expired", label=job["kind"])


def _forget_idle_demos() -> None:
    """A block of its own, and a failure is only logged: every job waits for
    the upkeep, and none of them depends on this."""
    try:
        with connection() as conn:
            gone = accounts.forget_idle_demos(conn, days=KEEP_IDLE_DEMO_DAYS)
    except psycopg.Error:
        logger.exception("could not delete idle demo workspaces")
        return
    if gone:
        logger.info("deleted %d idle demo workspaces", gone)


def _upkeep() -> tuple[int, int, dict[str, float]]:
    """The cross-workspace part of a drain: reap, promote, forget, measure."""
    with as_service(), transaction() as conn:
        reaped = _reap(conn)
    _count_expired(reaped)
    with as_service(), connection() as conn:
        promoted = jobs.promote_due_tasks(conn)
        jobs.promote_mail_checks(conn)
        jobs.forget_finished(conn, days=KEEP_SUCCEEDED_DAYS)
        idempotency.forget_expired(conn)
        llm_cache.forget_expired(conn, days=CACHE_DAYS)
        llm_repo.forget_idle(conn, prefix=intake.PREFIX)
        llm_repo.forget_idle(conn, prefix=demo_limit.PREFIX)
        ops.forget_old(conn)
        measured = jobs.durations(conn, kinds=list(KINDS), last=SAMPLE_RUNS)
    with as_service():
        _forget_idle_demos()
    for job in reaped:
        logger.warning("job %s (%s): lease ran out, now %s", job["id"], job["kind"], job["status"])
    expected = {kind: m["p95"] for kind, m in measured.items() if m["n"] >= MIN_SAMPLES}
    return len(reaped), promoted, expected


def _lease_next(
    kinds: list[str], worker: str, user_id: str | None, max_priority: int | None
) -> dict | None:
    if user_id is None:
        # Any workspace's job: the one place a lease spans them.
        with as_service(), connection() as conn:
            leased = jobs.lease(
                conn, kinds=kinds, worker=worker, lease_seconds=LEASE_SECONDS,
                max_priority=max_priority,
            )
    else:
        with as_user(user_id), connection() as conn:
            leased = jobs.lease(
                conn, kinds=kinds, worker=worker, lease_seconds=LEASE_SECONDS, user_id=user_id,
                max_priority=max_priority,
            )
    return leased[0] if leased else None


def drain(
    time_budget_s: float,
    *,
    user_id: str | None = None,
    worker: str | None = None,
    stop: threading.Event | None = None,
    max_priority: int | None = None,
) -> Drained:
    """Run jobs until none is runnable, the budget would not fit the next
    one, or `stop` is set. With `user_id`, only that workspace's tasks and
    jobs, as that workspace, judged by the kinds' expected durations. With
    `max_priority`, no job less urgent than that."""
    started = time.monotonic()
    worker = worker or worker_id()
    out = Drained()
    if user_id is None:
        out.reaped, out.promoted, expected = _upkeep()
    else:
        # Row level security keeps both to this workspace's rows.
        with as_user(user_id), transaction() as conn:
            reaped = _reap(conn)
            out.promoted = jobs.promote_due_tasks(conn, user_id=user_id)
        out.reaped = len(reaped)
        _count_expired(reaped)
        expected = {}
    while stop is None or not stop.is_set():
        remaining = time_budget_s - (time.monotonic() - started)
        fitting = [k for k, spec in KINDS.items() if expected.get(k, spec.expect_seconds) <= remaining]
        if not fitting:
            break
        job = _lease_next(fitting, worker, user_id, max_priority)
        if job is None:
            break
        out.ran.append(run_one(job))
    return out


# ── the long-running process ────────────────────────────────────────────


def _listen() -> psycopg.Connection | None:
    """A session of its own for LISTEN, apart from the pool. None if it
    cannot be had, and the worker polls instead."""
    if ":6543/" in settings.database_url:
        logger.warning("the transaction pooler cannot LISTEN; polling every %ss", POLL_SECONDS)
        return None
    try:
        return listen(CHANNEL)
    except psycopg.Error as exc:
        logger.warning("cannot LISTEN (%s); polling every %ss", exc, POLL_SECONDS)
        return None


def _seconds_to_next_job(max_priority: int | None) -> float:
    # Only jobs this lane would take: one left for the other lane is due
    # already, and waiting for it would be no wait at all, over and over.
    with as_service(), connection() as conn:
        wait = jobs.seconds_to_next(conn, kinds=list(KINDS), max_priority=max_priority)
    if wait is None:
        return POLL_SECONDS
    return max(0.0, min(POLL_SECONDS, wait))


def _wait(listener: psycopg.Connection | None, seconds: float, stop: threading.Event) -> psycopg.Connection | None:
    """Until a job is queued, `seconds` pass, or `stop`. In one-second steps,
    so a stop is noticed within a second wherever the signal lands."""
    deadline = time.monotonic() + seconds
    while not stop.is_set() and (left := deadline - time.monotonic()) > 0:
        if listener is None:
            stop.wait(min(1.0, left))
            continue
        try:
            if any(True for _ in listener.notifies(timeout=min(1.0, left), stop_after=1)):
                return listener
        except psycopg.Error:
            logger.warning("lost the LISTEN connection; reconnecting at the next drain")
            listener.close()
            return None
    return listener


def _lane(name: str, stop: threading.Event, max_priority: int | None) -> None:
    """Drain, sleep until there may be more, and again until `stop`."""
    listener: psycopg.Connection | None = None
    while not stop.is_set():
        try:
            if listener is None:
                listener = _listen()
            done = drain(math.inf, worker=name, stop=stop, max_priority=max_priority)
            if done.ran or done.reaped or done.promoted:
                logger.info(
                    "%s ran %d job(s), reaped %d, promoted %d task(s)",
                    name, len(done.ran), done.reaped, done.promoted,
                )
            listener = _wait(listener, _seconds_to_next_job(max_priority), stop)
        except Exception:
            logger.exception("%s: drain failed; trying again shortly", name)
            stop.wait(5)
    if listener is not None:
        listener.close()


def main() -> None:
    logs.setup()
    reporting.setup("worker")
    stop = threading.Event()

    def on_signal(signum: int, _frame: object) -> None:
        logger.info("signal %d: stopping after the current job", signum)
        stop.set()

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    me = worker_id()
    lanes = max(2, settings.worker_lanes)
    logger.info("worker %s started, %d lanes", me, lanes)
    others = [
        threading.Thread(
            target=_lane, args=(f"{me}:urgent", stop, jobs.SOMEONE_IS_WAITING), name="urgent"
        )
    ] + [
        threading.Thread(target=_lane, args=(f"{me}:{n}", stop, None), name=f"lane-{n}")
        for n in range(1, lanes - 1)
    ]
    for thread in others:
        thread.start()
    _lane(me, stop, None)
    for thread in others:
        thread.join()
    close_pool()
    logger.info("worker %s stopped", me)


if __name__ == "__main__":
    main()
