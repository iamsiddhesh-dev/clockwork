"""The worker: takes jobs off the queue (db/017_jobs.sql) and runs them.

One `drain(time_budget_s)`, three ways in:

- `POST /internal/worker/drain` (api.py), for serverless hosting, where no
  process lives between requests. pg_cron on the hosted database calls it
  every minute in which there is work (infra/supabase/worker-cron.sql); a
  GitHub Action calls it less often, as a backup.
- `python -m clockwork.worker`, a long-running process (compose's `worker`
  service). It drains, then sleeps until a NOTIFY says a job was queued or
  its poll interval passes, whichever is first.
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
far, and the next attempt starts from the top. So every kind must be safe to
run again, which each handler says how it is. See docs/adr/0008-job-queue.md.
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
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

import psycopg

from .config import settings
from .context import job_context
from .db import as_service, as_user, close_pool, connection, listen
from .repo import jobs
from .retry import retry_after_seconds, root_rate_limit_error, transient_error
from .scheduler import run_task_job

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
#: Successful runs of a kind before its measured p95 replaces the guess.
MIN_SAMPLES = 5
#: The p95 is taken over this many of the kind's latest successful runs.
SAMPLE_RUNS = 100
#: Succeeded jobs are deleted after this long. Dead ones stay until retried.
KEEP_SUCCEEDED_DAYS = 14
#: Attempts a dead job gets when a person retries it.
RETRY_ATTEMPTS = 3
#: The channel db/017's trigger notifies.
CHANNEL = "clockwork_job"


@dataclass(frozen=True)
class Kind:
    run: Callable[[dict], dict]
    #: Assumed p95 duration until enough runs have been recorded.
    expect_seconds: float
    #: The longest a run keeps its lease. A run still going after this
    #: stops renewing, its lease runs out, and the job is taken over; the
    #: stuck run can then no longer close it.
    timeout_seconds: float


KINDS: dict[str, Kind] = {
    # An agent run: several model calls and tools. Under Vercel's 300s.
    "scheduled_run": Kind(run_task_job, expect_seconds=60, timeout_seconds=280),
    # One model call and a few reads.
    "payment_check": Kind(run_task_job, expect_seconds=20, timeout_seconds=120),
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
                logger.warning("job %s ran past its timeout; letting its lease run out", job["id"])
                return
            try:
                # A new thread starts with no database scope of its own.
                with as_user(job["user_id"]), connection() as conn:
                    held = jobs.renew(
                        conn, job["id"], user_id=job["user_id"],
                        fence=job["attempts"], lease_seconds=LEASE_SECONDS,
                    )
            except Exception:
                logger.exception("could not renew the lease on job %s; trying again", job["id"])
                continue
            if not held:
                logger.warning("job %s: lease lost to another worker", job["id"])
                self.lost.set()
                return


def run_one(job: dict) -> dict:
    """Run a leased job and close it. Returns what happened, for the caller."""
    kind = KINDS[job["kind"]]
    user_id, fence = job["user_id"], job["attempts"]
    report = {"job_id": job["id"], "job_kind": job["kind"], "attempt": fence}
    started = time.monotonic()
    with as_user(user_id), job_context(job["id"]), _Lease(job, kind.timeout_seconds):
        try:
            result = kind.run(job)
        except Exception as exc:
            error = _error_text(exc)
            passing = transient_error(exc)
            delay = None
            if passing is not None:
                asked = (
                    retry_after_seconds(passing, default=0.0)
                    if root_rate_limit_error(passing) is not None
                    else 0.0
                )
                delay = backoff_seconds(fence, at_least=asked)
            with connection() as conn:
                status = jobs.fail(
                    conn, job["id"], user_id=user_id, fence=fence,
                    error=error, retry_in_seconds=delay,
                )
            log = logger.warning if status == "queued" else logger.error
            log("job %s (%s) attempt %d failed, now %s: %s", job["id"], job["kind"], fence, status, error)
            return report | {
                "status": status or "lost",
                "error": error,
                "retry_in_seconds": round(delay, 1) if status == "queued" and delay else None,
            }
        with connection() as conn:
            held = jobs.succeed(conn, job["id"], user_id=user_id, fence=fence)
    if not held:
        logger.warning("job %s finished after its lease was lost; its result was not recorded", job["id"])
    return result | report | {
        "status": "succeeded" if held else "lost",
        "seconds": round(time.monotonic() - started, 3),
    }


def _upkeep() -> tuple[int, int, dict[str, float]]:
    """The cross-workspace part of a drain: reap, promote, forget, measure."""
    with as_service(), connection() as conn:
        reaped = jobs.reap(conn)
        promoted = jobs.promote_due_tasks(conn)
        jobs.forget_finished(conn, days=KEEP_SUCCEEDED_DAYS)
        measured = jobs.durations(conn, kinds=list(KINDS), last=SAMPLE_RUNS)
    for job in reaped:
        logger.warning("job %s (%s): lease ran out, now %s", job["id"], job["kind"], job["status"])
    expected = {kind: m["p95"] for kind, m in measured.items() if m["n"] >= MIN_SAMPLES}
    return len(reaped), promoted, expected


def _lease_next(kinds: list[str], worker: str, user_id: str | None) -> dict | None:
    if user_id is None:
        # Any workspace's job: the one place a lease spans them.
        with as_service(), connection() as conn:
            leased = jobs.lease(conn, kinds=kinds, worker=worker, lease_seconds=LEASE_SECONDS)
    else:
        with as_user(user_id), connection() as conn:
            leased = jobs.lease(
                conn, kinds=kinds, worker=worker, lease_seconds=LEASE_SECONDS, user_id=user_id
            )
    return leased[0] if leased else None


def drain(
    time_budget_s: float,
    *,
    user_id: str | None = None,
    worker: str | None = None,
    stop: threading.Event | None = None,
) -> Drained:
    """Run jobs until none is runnable, the budget would not fit the next
    one, or `stop` is set. With `user_id`, only that workspace's tasks and
    jobs, as that workspace, judged by the kinds' expected durations."""
    started = time.monotonic()
    worker = worker or worker_id()
    out = Drained()
    if user_id is None:
        out.reaped, out.promoted, expected = _upkeep()
    else:
        # Row level security keeps both to this workspace's rows.
        with as_user(user_id), connection() as conn:
            out.reaped = len(jobs.reap(conn))
            out.promoted = jobs.promote_due_tasks(conn, user_id=user_id)
        expected = {}
    while stop is None or not stop.is_set():
        remaining = time_budget_s - (time.monotonic() - started)
        fitting = [k for k, spec in KINDS.items() if expected.get(k, spec.expect_seconds) <= remaining]
        if not fitting:
            break
        job = _lease_next(fitting, worker, user_id)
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


def _seconds_to_next_job() -> float:
    with as_service(), connection() as conn:
        at = jobs.next_run_after(conn)
    if at is None:
        return POLL_SECONDS
    wait = (datetime.fromisoformat(at) - datetime.now(timezone.utc)).total_seconds()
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


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    stop = threading.Event()

    def on_signal(signum: int, _frame: object) -> None:
        logger.info("signal %d: stopping after the current job", signum)
        stop.set()

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    me = worker_id()
    logger.info("worker %s started", me)
    listener: psycopg.Connection | None = None
    while not stop.is_set():
        try:
            if listener is None:
                listener = _listen()
            done = drain(math.inf, worker=me, stop=stop)
            if done.ran or done.reaped or done.promoted:
                logger.info(
                    "ran %d job(s), reaped %d, promoted %d task(s)",
                    len(done.ran), done.reaped, done.promoted,
                )
            listener = _wait(listener, _seconds_to_next_job(), stop)
        except Exception:
            logger.exception("drain failed; trying again shortly")
            stop.wait(5)
    if listener is not None:
        listener.close()
    close_pool()
    logger.info("worker %s stopped", me)


if __name__ == "__main__":
    main()
