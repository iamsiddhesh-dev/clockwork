# adr-0017: logs with ids, errors without words, an ops page from sql

status: accepted · date: 2026-12-23

## context
nothing tied one line of output to another. a message coming in and a job dying wrote 9 lines of plain text: none named a request, a run or a job, and nothing connected the request to the job it queued. on the hosted api there was no logging setup at all, so info lines were dropped. errors reached nobody. and no screen said how the queue or the free models were doing.

two constraints shape it. what this app handles is clients' messages, some read from gmail, and an exception's text often quotes them. and vercel's free plan keeps runtime logs for about an hour.

## decision
- one json object per line on stdout, from the standard library, with `request_id`, `run_id` and `job_id` when there are any. a job keeps the request_id that queued it in its payload.
- the request line has the route's template, never the path: paths hold ids, and an opt-out link's path holds its secret.
- sentry events are rebuilt from an allowlist, in the api and in the web app: exception types, the stack without variables, the log message as written without its arguments, and the ids. no framework integration, so no request is read at all.
- the web app fetches the sentry sdk when there is first an error, not with the page.
- the ops page is sql over the tables that already hold the history (jobs, approvals, the ledger, the model buckets). what leaves no history (how a model call ended, a lease running out) is counted as it happens in `ops_tally`, a row per hour, name and label.
- the owner is the workspace named by `OWNER_USER_ID`. everyone else gets 404.

## rejected alternatives
- sentry's defaults with personal data off: still sends exception messages and urls.
- scrubbing messages with patterns: finds addresses and misses names and a client's own sentences.
- `@sentry/nextjs`: the supported route, but it puts the sdk in every page and wraps the build. we need two calls.
- a row per model call for the ops page: grows with traffic, to answer questions about hours.
- reading the counts back out of the logs: they are gone in an hour.
- tracing (opentelemetry): spans with nowhere free to keep them, for one api and one worker.
- an owner flag in the database: anything that can write the table can make an owner.

## consequences
- a sentry event says where the code broke and not on what. for a job that gave up, the words are in `job.last_error` and on its run, found by the job id. for a failed request they are in the host's log for about an hour, then gone.
- "one search finds a click and all it set off" holds only while the host still has the lines.
- the web stack traces need the source maps to be public. the source is public already.
- each model call writes one counter row, in the same statement as the settle, so no extra round trip. counts are kept 30 days.
- a log message must not be an f-string, or its values would reach sentry. ruff's G004 checks it.
