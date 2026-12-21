# scheduled work becomes jobs, and `limit 1` leased two

## problem
follow-ups, quote checks and payment checks ran inside whichever request found them due. on vercel that request was a github action asked to fire every five minutes. a task cut off by vercel's 300-second limit stayed `running` forever, because nothing came back to close it, and a passing rate limit was "retried" by flipping the status back with no wait. the slow routes (sync, score, pitch, approve) need the same machinery next, so it had to be a queue and not a better tick.

## measurement
`gh run list` over 331 scheduled runs of the five-minute action: a median of 4.4 hours between runs, 10 hours at worst, and one stretch of 38 days with none. a due task waited hours. locally the tick cost 1 round trip with nothing due and 28 for three tasks (`docs/perf/jobs.md`).

## options
- keep tasks and fix the tick (expire `running`, add backoff): the routes would still need a queue of their own.
- a job per task, written when the task is armed: two copies of every due date to keep in step, and the lease query would have to add each workspace's demo clock offset per row.
- promote due tasks into jobs at the moment they come due, in one statement that also marks the task.
- a fixed long lease, or a short lease renewed while the job runs.
- an external queue, or postgres with `for update skip locked`.
- who wakes the worker on vercel: the github action, vercel cron (daily on the free plan), or pg_cron with pg_net from the database itself.

## decision
a `job` table in postgres, separate from `task`; promotion in one sql function; a 30-second lease renewed every 10 seconds up to a per-kind timeout; the attempt number as the fencing token; backoff with jitter for passing failures only, and a dead letter list with a retry button. pg_cron calls the drain every minute, but only after asking postgres whether there is work. the long-running local worker is woken by NOTIFY. (docs/adr/0008-job-queue.md)

## result
- the first parallel test failed: a drain asked for one job and got two. the pick was `select … limit 1 for update skip locked` as a subquery joined into the `update`. postgres ran that subquery again for the next joined row; the second run skipped the row the first had just locked, as `skip locked` should, and returned the next one. the plan's own `where id in (…)` has the same shape. a `materialized` cte runs once. the promotion function had the same pattern and got the same fix.
- a test killing a real worker process right after it saved a payment reminder: the lease ran out, the next drain took the job over on attempt 2, found the reminder already waiting and drafted no second one, and the killed run was closed as failed instead of showing `running` forever.
- forty jobs, six drains at once: each ran exactly once.
- on a table of 225,000 jobs the lease takes 3 ms. two queries that ran on every drain did not hold up: the per-kind p95 (155 ms, reading a week of successes) and the cleanup of old jobs (2.9 s for a backlog). both now do a bounded amount of work: the last 100 runs per kind through an index, and 500 rows at a time.
- the queue costs 5 round trips per drain and about 13 per job; on vercel the drain is only called when there is something to do.

## lesson
`limit` in a locking subquery is a promise postgres does not keep once the subquery can run more than once; make it a cte that runs once, and test the count with workers racing, not one at a time. and a query that runs on every drain has to be measured at the table size the queue will reach, not the size it starts at.
