"""The job queue against a real postgres: leases, retries, the dead letter
list, and what happens when workers race or die.

Each test uses a kind of its own, so a drain here runs only this test's
jobs whatever else the stack holds, and the promotion of due tasks is
switched off for drains that span workspaces (the scheduler tests cover it).
"""

import threading
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import psycopg
from psycopg import OperationalError

from clockwork import worker
from clockwork.db import as_service, as_user, connection
from clockwork.repo import jobs
from tests import LOCAL_DATABASE_URL
from tests.integration.base import DatabaseTest


class JobTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.kind = f"test-{uuid.uuid4().hex[:8]}"

    def job(self, user: str | None = None, **values) -> str:
        values = {"kind": self.kind} | values
        return self.insert("job", user_id=user or self.me, **values)

    def get(self, job: str) -> dict:
        return self.row("job", id=job)

    @contextmanager
    def handler(self, run, *, expect: float = 0.1, timeout: float = 60.0, **others):
        """While inside, the worker knows only these kinds and promotes no tasks."""
        kinds = {self.kind: worker.Kind(run, expect, timeout)} | others
        with patch.dict(worker.KINDS, kinds, clear=True), \
                patch("clockwork.repo.jobs.promote_due_tasks", lambda *a, **k: 0):
            yield

    def lease(self, **kw) -> list[dict]:
        with as_service(), connection() as conn:
            return jobs.lease(conn, kinds=[self.kind], worker="test", lease_seconds=30, **kw)

    def expire(self, job: str) -> None:
        self.db.execute(
            "update job set lease_until = now() - interval '1 second' where id = %s", [job]
        )

    def reap(self) -> list[dict]:
        with as_user(self.me), connection() as conn:
            return jobs.reap(conn)


class LeaseTest(JobTest):
    def test_one_job_and_many_workers_make_one_winner(self):
        job = self.job()
        taken = self.at_once(*[self.lease] * 8)
        winners = [t for t in taken if t]
        self.assertEqual(len(winners), 1)
        self.assertEqual(winners[0][0]["id"], job)
        self.assertEqual((self.get(job)["status"], self.get(job)["attempts"]), ("leased", 1))

    def test_a_lease_takes_exactly_the_number_asked_for(self):
        for _ in range(5):
            self.job()
        self.assertEqual(len(self.lease(limit=1)), 1)
        self.assertEqual(len(self.lease(limit=3)), 3)
        self.assertEqual(len(self.lease(limit=3)), 1)

    def test_urgent_and_runnable_first_and_only_the_kinds_asked_for(self):
        now = datetime.now(timezone.utc)
        later = self.job(run_after=now + timedelta(minutes=5))
        low = self.job(priority=200, run_after=now - timedelta(minutes=9))
        old = self.job(run_after=now - timedelta(minutes=2))
        new = self.job(run_after=now - timedelta(minutes=1))
        other_kind = self.job(kind=self.kind + "-other")
        order = [self.lease()[0]["id"] for _ in range(3)]
        self.assertEqual(order, [old, new, low])
        self.assertEqual(self.lease(), [])
        self.assertEqual(self.get(later)["status"], "queued")
        self.assertEqual(self.get(other_kind)["status"], "queued")

    def test_a_workspace_leases_only_its_own_jobs(self):
        theirs = self.job(self.other)
        with as_user(self.me), connection() as conn:
            mine = jobs.lease(conn, kinds=[self.kind], worker="t", lease_seconds=30)
        self.assertEqual(mine, [])
        self.assertEqual(self.get(theirs)["status"], "queued")


class UrgentLaneTest(JobTest):
    """The lane that takes only what a person is waiting for."""

    def test_it_leaves_everything_else(self):
        background, clicked = self.job(), self.job(priority=jobs.SOMEONE_IS_WAITING)
        with self.handler(lambda j: {}):
            done = worker.drain(60, max_priority=jobs.SOMEONE_IS_WAITING)
        self.assertEqual([r["job_id"] for r in done.ran], [clicked])
        self.assertEqual(self.get(background)["status"], "queued")

    def test_it_does_not_spin_on_a_job_it_leaves(self):
        self.job()
        with self.handler(lambda j: {}):
            self.assertEqual(worker._seconds_to_next_job(None), 0.0)  # by the database's clock
            self.assertEqual(
                worker._seconds_to_next_job(jobs.SOMEONE_IS_WAITING), worker.POLL_SECONDS
            )


class DrainTest(JobTest):
    def test_parallel_drains_run_every_job_exactly_once(self):
        made = {self.job(self.me if i % 2 else self.other) for i in range(40)}
        seen: list[str] = []
        lock = threading.Lock()

        def run(job):
            with lock:
                seen.append(job["id"])
            time.sleep(0.005)
            return {}

        with self.handler(run):
            reports = self.at_once(*[lambda: worker.drain(60)] * 6)
        self.assertEqual(Counter(seen), Counter(made), "each job ran once")
        self.assertEqual(sum(len(r.ran) for r in reports), 40)
        statuses = {r["status"] for r in self.db.execute(
            "select status from job where kind = %s", [self.kind])}
        self.assertEqual(statuses, {"succeeded"})

    def test_a_job_runs_as_its_workspace(self):
        job = self.job(self.other)
        scopes = []

        def run(j):
            with connection() as conn:  # no scope given: the worker's
                scopes.append(conn.execute("select auth.uid()::text as me").fetchone()["me"])
            return {}

        with self.handler(run):
            worker.drain(60)
        self.assertEqual(scopes, [self.other])
        self.assertEqual(self.get(job)["status"], "succeeded")

    def test_only_kinds_that_fit_the_budget_are_leased(self):
        slow = self.job(kind=self.kind + "-slow")
        fast = self.job()
        slow_kind = {self.kind + "-slow": worker.Kind(lambda j: {}, 100, 200)}
        with self.handler(lambda j: {}, expect=1, **slow_kind):
            done = worker.drain(10)
        self.assertEqual([r["job_id"] for r in done.ran], [fast])
        self.assertEqual(self.get(slow)["status"], "queued")

    def test_a_kinds_measured_p95_replaces_its_guess(self):
        for _ in range(worker.MIN_SAMPLES):
            self.job(status="succeeded", leased_at=datetime.now(timezone.utc) - timedelta(seconds=50),
                     finished_at=datetime.now(timezone.utc))
        queued = self.job()
        with self.handler(lambda j: {}, expect=1):
            worker.drain(20)  # guessed 1s, measured 50s
        self.assertEqual(self.get(queued)["status"], "queued")


class FailureTest(JobTest):
    def test_a_passing_failure_backs_off_and_a_real_one_is_dead(self):
        passing, broken = self.job(), self.job(priority=200)
        errors = {passing: OperationalError("connection lost"), broken: ValueError("bug")}

        def run(job):
            raise errors[job["id"]]

        with self.handler(run):
            done = worker.drain(60)
        by_job = {r["job_id"]: r for r in done.ran}
        self.assertEqual(by_job[passing]["status"], "queued")
        self.assertGreaterEqual(by_job[passing]["retry_in_seconds"], worker.BACKOFF_BASE_SECONDS / 2)
        self.assertGreater(self.get(passing)["run_after"], datetime.now(timezone.utc))
        self.assertEqual(by_job[broken]["status"], "dead")
        dead = self.get(broken)
        self.assertIn("ValueError: bug", dead["last_error"])
        self.assertIsNotNone(dead["finished_at"])

    def test_attempts_run_out(self):
        job = self.job(attempts=4, max_attempts=5)

        def run(j):
            raise OperationalError("still down")

        with self.handler(run):
            worker.drain(60)
        self.assertEqual((self.get(job)["status"], self.get(job)["attempts"]), ("dead", 5))


class LeaseExpiryTest(JobTest):
    def test_a_dead_workers_job_goes_back_to_the_queue(self):
        job = self.job()
        self.lease()
        run = self.insert("agent_run", user_id=self.me, trigger_type="schedule", job_id=job)
        self.expire(job)
        reaped = self.reap()
        self.assertEqual([(r["id"], r["status"]) for r in reaped], [(job, "queued")])
        row = self.get(job)
        self.assertEqual((row["status"], row["attempts"], row["lease_until"]), ("queued", 1, None))
        self.assertIn("lease ran out", row["last_error"])
        self.assertEqual(self.row("agent_run", id=run)["status"], "failed")
        self.assertEqual(self.lease()[0]["attempts"], 2)

    def test_a_lease_that_ran_out_on_the_last_attempt_is_dead(self):
        job = self.job(max_attempts=1)
        self.lease()
        self.expire(job)
        self.reap()
        self.assertEqual(self.get(job)["status"], "dead")

    def test_a_live_lease_is_left_alone(self):
        job = self.job()
        self.lease()
        self.assertEqual(self.reap(), [])
        self.assertEqual(self.get(job)["status"], "leased")

    def test_a_worker_that_lost_its_lease_cannot_close_the_job(self):
        job = self.job()
        first = self.lease()[0]["attempts"]
        self.expire(job)
        self.reap()
        second = self.lease()[0]["attempts"]
        with as_user(self.me), connection() as conn:
            self.assertFalse(jobs.succeed(conn, job, user_id=self.me, fence=first))
            self.assertIsNone(jobs.fail(conn, job, user_id=self.me, fence=first, error="x",
                                        retry_in_seconds=None))
            self.assertFalse(jobs.renew(conn, job, user_id=self.me, fence=first, lease_seconds=60))
            self.assertTrue(jobs.succeed(conn, job, user_id=self.me, fence=second))
        self.assertEqual(self.get(job)["status"], "succeeded")

    def test_a_running_job_keeps_renewing_its_lease(self):
        job = self.job()
        reaped = []

        def run(j):
            time.sleep(2.0)
            reaped.extend(self.reap())  # a second worker looking, past the first lease
            time.sleep(0.3)
            return {}

        with self.handler(run), patch.object(worker, "LEASE_SECONDS", 1.0), \
                patch.object(worker, "RENEW_EVERY_SECONDS", 0.2):
            report = worker.drain(60).ran[0]
        self.assertEqual(reaped, [])
        self.assertEqual(report["status"], "succeeded")
        self.assertEqual(self.get(job)["attempts"], 1)

    def test_a_job_stuck_past_its_timeout_is_taken_over(self):
        job = self.job()
        reaped = []

        def run(j):
            if j["attempts"] == 1:  # stuck: stops renewing at its timeout
                time.sleep(2.0)
                reaped.extend(self.reap())
            return {}

        with self.handler(run, timeout=0.3), patch.object(worker, "LEASE_SECONDS", 0.6), \
                patch.object(worker, "RENEW_EVERY_SECONDS", 0.1):
            stuck, retried = worker.drain(60).ran
        self.assertEqual([r["id"] for r in reaped], [job])
        self.assertEqual(stuck["status"], "lost", "the stuck run could not close it")
        self.assertEqual((retried["status"], retried["attempt"]), ("succeeded", 2))
        self.assertEqual(self.get(job)["status"], "succeeded")


class NotifyTest(JobTest):
    def notified(self, action) -> bool:
        with psycopg.connect(LOCAL_DATABASE_URL, autocommit=True) as listener:
            listener.execute(f"listen {worker.CHANNEL}")
            action()
            return any(True for _ in listener.notifies(timeout=0.5, stop_after=1))

    def test_a_runnable_job_wakes_a_listening_worker(self):
        self.assertTrue(self.notified(lambda: self.job()))

    def test_leases_renewals_and_backoffs_do_not(self):
        job = self.job()
        later = datetime.now(timezone.utc) + timedelta(minutes=5)
        self.assertFalse(self.notified(lambda: self.job(run_after=later)))
        self.assertFalse(self.notified(self.lease))
        with as_user(self.me), connection() as conn:
            self.assertFalse(self.notified(
                lambda: jobs.renew(conn, job, user_id=self.me, fence=1, lease_seconds=30)))
        with as_user(self.me), connection() as conn:
            self.assertFalse(self.notified(
                lambda: jobs.fail(conn, job, user_id=self.me, fence=1, error="x", retry_in_seconds=60)))

    def test_the_long_running_worker_picks_a_job_up_at_once(self):
        ran = threading.Event()
        stop = threading.Event()

        def run(j):
            ran.set()
            return {}

        with self.handler(run), patch.object(worker, "POLL_SECONDS", 30.0):
            loop = threading.Thread(target=self._loop, args=(stop,), daemon=True)
            loop.start()
            time.sleep(0.5)  # let it drain the nothing there is and start waiting
            queued = time.monotonic()
            self.job()
            picked = ran.wait(5)
            waited = time.monotonic() - queued
            stop.set()
            loop.join(5)
        self.assertTrue(picked)
        self.assertLess(waited, 2.0, "woken by NOTIFY, not by the 30s poll")

    def _loop(self, stop: threading.Event) -> None:
        listener = worker._listen()
        try:
            while not stop.is_set():
                worker.drain(60, worker="loop", stop=stop)
                listener = worker._wait(listener, worker.POLL_SECONDS, stop)
        finally:
            if listener is not None:
                listener.close()


class DeadLetterRouteTest(JobTest):
    def test_the_list_shows_this_workspaces_dead_jobs(self):
        dead = self.job(status="dead", last_error="ValueError: bug", attempts=1)
        self.job(self.other, status="dead", attempts=1)
        self.job()
        r = self.call("GET", "/jobs?status=dead")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([j["id"] for j in r.json()], [dead])
        self.assertEqual(r.headers["X-Total-Count"], "1")

    def test_retry_sends_a_dead_job_back_with_more_attempts(self):
        dead = self.job(status="dead", attempts=5, max_attempts=5, finished_at=datetime.now(timezone.utc))
        r = self.post(f"/jobs/{dead}/retry")
        self.assertEqual(r.status_code, 200)
        row = self.get(dead)
        self.assertEqual((row["status"], row["max_attempts"]), ("queued", 5 + worker.RETRY_ATTEMPTS))
        self.assertIsNone(row["finished_at"])

    def test_only_a_dead_job_of_ones_own_can_be_retried(self):
        queued = self.job()
        theirs = self.job(self.other, status="dead", attempts=1)
        self.assertEqual(self.post(f"/jobs/{queued}/retry").status_code, 409)
        self.assertEqual(self.post(f"/jobs/{theirs}/retry").status_code, 404)
        self.assertEqual(self.get(theirs)["status"], "dead")
