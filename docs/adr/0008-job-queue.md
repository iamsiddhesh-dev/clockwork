# adr-0008: a job queue in postgres, with leases

status: accepted · date: 2026-12-21

## context
scheduled work (follow-ups, quote and payment checks) ran from `task` rows: a tick found due tasks, set each to `running` and ran it in the same request. a task cut off mid-run (vercel kills a request at 300 s) stayed `running` forever, since nothing came back to close it. retries were a status flip back to `pending`, with no backoff. on vercel the tick came from a github action asked to run every 5 minutes; it really ran a median of 4.4 hours apart, at worst 10 hours, and once not at all for 38 days (`docs/perf/jobs.md`). the slow routes (sync, score, pitch, approve) are to move onto the same machinery next, so it has to hold more than the scheduler.

constraints: free tiers only (vercel hobby: 1m invocations and 4 active cpu hours a month), supabase's transaction pooler (no session state), and row level security on every table (adr-0007).

## decision
- a `job` table, apart from `task`. a task says what should happen and when; a job is one execution: status `queued | leased | succeeded | dead`, `attempts`, `max_attempts`, `run_after`, `lease_until`, `leased_by`, `last_error`, and an idempotency key unique per workspace. row level security like every table.
- a due task is promoted into a job by one sql function, `promote_due_tasks`, which also moves the task to `running` in the same statement. the job names the task and the due date it fired for, and does nothing if the task has since been re-armed, cancelled or finished. its kind names the code path: `payment_check` or `scheduled_run`.
- a worker leases with `update … from (select … for update skip locked limit n)`, the pick written as a `materialized` cte. leasing counts the attempt. the lease is 30 s, renewed every 10 s by a thread while the job runs, up to the kind's timeout. a worker that dies stops renewing; its lease runs out and the next drain puts the job back in the queue (or marks it dead on its last attempt) and closes the run it had open as failed.
- `attempts` is the fencing token. succeed, fail and renew only match the attempt they leased; a worker whose lease was taken over cannot close the job.
- only passing failures are retried (rate limits, timeouts, dropped connections; `retry.transient_error`): exponential backoff from 10 s to 15 minutes with equal jitter, never sooner than a provider's retry-after. anything else, and the last attempt, is `dead`. dead jobs are listed on the runs page with a retry button, which gives three more attempts.
- delivery is at least once, so every handler is safe to run again. the scheduled ones are: a re-armed task stops the second attempt, and a payment check skips an invoice that already has a reminder waiting.
- one `drain(time_budget_s)` with three callers: `python -m clockwork.worker` locally (compose), woken by `listen/notify`, polling every 30 s; `post /internal/worker/drain` on vercel, called by pg_cron every minute but only when `job_work_waiting()` says there is work; and `/clock/advance` for one workspace. a drain only leases a kind whose p95 over its last 100 runs fits the budget left.
- the github action stays, every 2 hours, as a backup caller.

## rejected alternatives
- a job per task created when the task is armed, with `run_after` = due date (the plan's first shape, and why its lease query joined the demo clock offset): two copies of the due date to keep in step on every arm, re-arm and cancel, and the lease could not use an index range on `run_after` when each row adds its own workspace's offset. promotion keeps one copy and puts the clock offset in one query.
- a status `failed` beside `dead`: both mean a person has to look, and `last_error` says why. river and oban also have one terminal failure state.
- retrying every failure up to `max_attempts`: a real bug in an agent run would spend model calls five times and could draft five cards.
- a long fixed lease (5–10 minutes) instead of renewal: a dead worker's job would wait that long, and a run longer than the lease would be taken over while still going. renewal makes the lease a liveness signal and the timeout a separate number.
- `where id in (select … for update skip locked limit 1)`, or the same subquery in `from`, as the plan wrote it: postgres re-ran the subquery per joined row, the second run skipped the row the first had just locked, and `limit 1` leased two jobs. caught by a test; a materialized cte runs once.
- calling the drain from pg_cron every minute unconditionally: 43,200 vercel invocations a month, mostly cold starts that do nothing, against 4 active cpu hours. the check runs inside postgres instead.
- vercel cron: once a day on the free plan.
- an external queue (sqs, redis, a hosted queue): another service and free tier to watch, and its writes could not share a transaction with ours. postgres is already there and `skip locked` is enough at this size.
- the in-process 30 s timer (apscheduler) in the api: runs once per api process, and never on vercel. the worker is its own process.

## consequences
- crash recovery takes up to the lease (30 s) plus the next drain: on vercel up to about a minute and a half, locally under a minute.
- a run that does not finish within its kind's timeout (280 s for an agent run) is taken over while it may still be running; its writes up to then stay. handlers must stay idempotent, and the agent loop itself is not yet (a resumed run starts from the top).
- the queue costs 5 round trips per drain plus about 13 per job; small next to runs of 10–60 s.
- new kinds need a `Kind` entry in `worker.py` with an expected duration and a timeout, and must be safe to run twice.
- the hosted schedule lives outside the migrations (`infra/supabase/worker-cron.sql`), applied by hand after the deploy.
- revisit: heartbeat failures under load, and whether a drain should run jobs in parallel once routes enqueue work.
