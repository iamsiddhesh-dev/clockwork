# what the logs can tie together, and what watching costs

measured 2026-12-23 on the local stack.

## one message in, one job dying

`apps/agent/scripts/measure_logs.py`: the api as its own process, one intake message, one job that cannot succeed, one drain. before and after are the same script.

| | before | after |
|---|---|---|
| lines written | 9 | 12 |
| lines that are json | 0 | 12 |
| lines with a `request_id` field | 0 | 5 |
| lines with a `run_id` field | 0 | 2 |
| lines with a `job_id` field | 0 | 5 |
| lines naming the message's run | 0 | 2 |
| lines that find the request and what it queued, by one id | 0 | 3 |

the extra lines are "queued a job" and "job finished".

## what it costs

`apps/agent/scripts/measure_ops.py`, medians.

| | without | with |
|---|---|---|
| settling a model call, and counting it | 3.81 ms | 4.11 ms (same round trip) |
| a request, named and logged (in process) | 1.87 ms | 1.80 ms (no difference to measure) |

| ops page, the api's work | |
|---|---|
| 1,000 jobs and ledger rows | 14.3 ms |
| 100,000 jobs and ledger rows | 239.5 ms |

at 100,000 rows the pickup-time percentiles are 108 ms of it and today's ledger sum 32 ms; the rest are under 10 ms each. 100,000 jobs in a week is far past what the free models can serve, so no index was added to the busiest table for a page one person opens.

## javascript on the sign-in page, gzipped

the scripts in the served html of a `next build`, `next start`.

| | bytes |
|---|---|
| before | 191,871 |
| after, no dsn | 194,918 |
| after, with a dsn | 195,262 |

the 3 kB is the error screens and the hook that listens for errors. the sentry sdk is a separate chunk of 33,966 bytes, fetched only when there is something to report.

## checked by hand, against a stand-in for sentry on this machine
- a job that gave up, an error in the browser and an error while the server rendered a page each arrived once.
- none carried the client's address or words that were in the error's message or the request.

## not measured
- anything on the hosted app: a real sentry project, the wait to send an event before a serverless instance freezes (up to 2 s, only on a request that reported one), and the ops page against the hosted database.
