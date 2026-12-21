# job queue: pickup, overhead and the queries at scale

date: 2026-12-21. before is the scheduler as it was on `111d2ec`: `tick_all_due` found due tasks and ran up to three per call of `POST /tasks/tick`. after is the job queue (docs/adr/0008-job-queue.md).

## how soon a due task runs
the hosted scheduler was a github action with `cron: "*/5 * * * *"` calling `/tasks/tick`. from `gh run list` over its 331 scheduled runs (2026-09-13 to 2026-12-21):

| | gap between scheduled runs |
|---|---|
| asked for | 5 min |
| p50 | 261 min (4.4 h) |
| p90 | 409 min |
| max under a day | 607 min |
| outage | 38 days with no run (2026-11-13 to 2026-12-21) |

so a task due at a random moment waited about half a gap on average, over two hours, before it ran.

| after | how soon a due task or queued job starts |
|---|---|
| hosted: pg_cron every minute, drain only when `job_work_waiting()` | within 60 s (not yet measured live: the schedule goes on after the deploy) |
| local worker, a job queued | 0.21 s from the insert to the job done (compose `worker`, a paid invoice's payment check, no model call); the NOTIFY arrives on commit. `NotifyTest` asserts under 2 s |
| local worker, a task coming due | 21.7 s in the same run: the next 30 s poll, then 0.68 s from promotion to done |
| a worker dies mid-job | the 30 s lease, then the next drain |

## what the machinery costs per call
`scripts/measure_scheduler.py`, api in process against local postgres in docker on windows, the agent run faked, 20 calls each. round trips counted as `scripts/wire.py` does. before: `--route /tasks/tick`.

| | round trips before | after | p50 before | after | p95 before | after |
|---|---|---|---|---|---|---|
| nothing due | 1 | 5 | 68 ms | 34 ms | 140 | 51 |
| 3 follow-ups due | 28 | 44 | 236 ms | 139 ms | 514 | 1078 |

the idle drain does more (reap, promote, forget, durations, one empty lease) and on vercel it only runs when postgres says there is work. per job it costs about 13 round trips against 9: the lease, the firing check, the task's last write and closing the job, each its own block as the workspace. at roughly 10 ms a round trip hosted that is about 0.1 s against runs of 10 to 60 s (`docs/perf/baseline.md`), so not chased. local timings on windows docker swing widely (p95s above); the round trips are the stable number.

## the queries on a large table
`scripts/explain_jobs.py`: 225,050 jobs in one workspace (200,000 succeeded over 40 days, 20,000 dead, 5,000 queued for later, 50 runnable), each query 20 times inside a rolled-back transaction, local.

| query | p50 | p95 | plan |
|---|---|---|---|
| lease one job | 2.9 ms | 43 | index scan on `job_queued` (priority, run_after) where queued |
| reap expired leases | 1.7 | 6.4 | index scan on `job_leased` |
| p95 duration per kind, last 100 runs each | 2.9 | 93 | index scan on `job_succeeded_kind`, once per kind |
| delete old succeeded jobs, 500 at a time | 31 | 42 | worst case: 130,000 rows past 14 days |
| `job_work_waiting()` | 1.6 | 20 | two `exists` on the partial indexes |
| `promote_due_tasks()` | 3.5 | 24 | |

in the first version, the p95 query read every success of the last 7 days (155 ms p50, 546 p95) and the cleanup deleted everything past 14 days in one statement (2,876 ms p50, 5,766 p95).

both run on every drain and grew with the table; now each does a bounded amount of work per drain.

## vercel invocations
hobby includes 1m invocations and 4 active cpu hours a month. a drain called every minute regardless would be 43,200 invocations, most of them cold starts with nothing to do. gated in postgres, an idle minute is two index lookups there and no invocation; the github backup adds 360 a month.

## not measured
- pickup on the hosted database, and a drain's cost on vercel: after the deploy and the pg_cron setup.
- the lease renewal thread under a slow database.
