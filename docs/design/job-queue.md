# job queue

anything slower than a page load runs as a job: agent runs, pitches, quotes, reminders, lead searches, mail checks, sending. the queue is one postgres table. code: `worker.py`, `repo/jobs.py`, `db/017_*.sql`, `infra/supabase/worker-cron.sql`. why a table and not a broker: [adr-0001](../adr/0001-serverless-with-postgres-queue.md), [adr-0008](../adr/0008-job-queue.md).

## what it promises
- a job runs at least once. it can run twice, so every kind of job is safe to repeat.
- a worker that has lost its job cannot save anything for it.
- a job that cannot succeed ends in a list a person can see. nothing is dropped quietly.
- the same work is not queued twice: `(user_id, idempotency_key)` is unique.

## states

```mermaid
stateDiagram-v2
    [*] --> queued: enqueue
    queued --> leased: taken
    leased --> succeeded: done
    leased --> queued: try later
    leased --> dead: gave up
    dead --> queued: retried by a person
    succeeded --> [*]: deleted after 14 days
```

a job goes back to `queued` after a passing failure, when there is no allowance for it, or when its lease runs out ([when it fails](#when-it-fails)). a person's retry gives a dead job three more attempts.

a check in the database keeps `leased` and `lease_until` together: one is never set without the other.

## taking a job
one statement picks the next runnable job by priority, then time, then id, skipping rows another worker has locked (`for update skip locked`). it sets a 30-second lease and adds one to `attempts`.

the pick sits in a `materialized` cte. written as a subquery, postgres was free to run it again for each row, and `limit 1` leased two jobs.

while the job runs, a thread renews the lease every 10 seconds. it stops at the time limit for that kind of job, so a job that hangs loses its lease instead of holding it for ever.

## the fence
`attempts` is also the fencing token. renewing, finishing and failing all match `status = 'leased' and attempts = <mine>`. take a worker that is slow, not dead:

```mermaid
sequenceDiagram
    participant A as worker a
    participant P as postgres
    participant B as worker b
    A->>P: lease (attempt 1)
    Note over A: stalls for 40 s
    P->>P: lease expired, back to queued
    B->>P: lease (attempt 2)
    A->>P: save (attempt 1)
    P-->>A: no such lease, rolled back
    B->>P: save (attempt 2)
```

a job's own writes check the same thing from inside their transaction. `jobs.hold()` takes a share lock on the job row, so the job cannot be freed or taken by anyone else until that transaction ends. checking first and writing later would leave a gap between the two.

## when it fails

| what happened | what the queue does |
|---|---|
| provider down, network error, database connection lost | retry after 10, 20, 40… seconds, at most 15 minutes, with jitter. never sooner than the provider asked for |
| no free model has room | wait until one does, without spending an attempt, for up to 48 hours from when the job was made |
| the sending limit is reached | wait, without spending an attempt |
| a bug, a refused request, bad input | dead at once. a retry would only fail again |
| the worker vanished | back to queued when the lease runs out, or dead if that was the last attempt |

an attempt that should not count is given back by raising `max_attempts`, because `attempts` is the fence and must never go down.

five attempts is the default. when a job dies, its `gave_up` step runs in the same transaction, so an approval it was carrying out goes back to the freelancer instead of hanging.

## who runs it
there is one function, `drain(budget)`. three things call it.

| caller | when |
|---|---|
| `POST /internal/worker/drain` | hosted. behind a secret, with a 240-second budget inside vercel's 300 |
| `python -m clockwork.worker` | anywhere a process can stay up. 8 lanes by default, one kept for jobs someone is waiting for |
| the demo's jump ahead | in the request, for that workspace only |

each drain first tidies up: expired leases, due tasks, due mail checks, old jobs. then it takes jobs until the budget is used. it only takes a kind of job whose p95 over recent runs fits the time left, so it does not start a long one that vercel would cut off.

**waking up.** nothing is running on vercel between requests, so the database makes the call. every minute pg_cron turns due tasks into jobs and calls the api only if there is work. a trigger calls it at once for a job with someone waiting (priority 10, background is 100). a github action every two hours covers pg_cron being off.

**tasks into jobs.** one statement marks the task as running and inserts its job with the key `task:<id>:<attempts>`, so two schedulers cannot queue it twice. if a task was moved to another time after its job was made, the job sees that and does nothing.

## lock order
every transaction that takes more than one lock takes them in this order, so two cannot wait on each other: idempotency key, job, approval, quote or invoice, thread, deal, task, outbox. raising an invoice also locks the account, before the quote.

## numbers
from [docs/perf/jobs.md](../perf/jobs.md) and [docs/perf/load.md](../perf/load.md).

- github's cron was asked to run every 5 minutes and ran a median of 4.4 hours apart. pg_cron looks every minute, so a due check-in waits at most about that long. this is by design and was not timed on the live site.
- a job queued on a local worker was done 0.21 seconds later, for one that calls no model.
- 0.29 jobs a second with 2 lanes, 1.22 with 8.

## limits
- on vercel, drains overlap only when calls do. there is no fixed number of lanes.
- the 48-hour wait and the 15-minute backoff are choices, not measurements.
- the longest job allowed is 280 seconds, because of the platform.
