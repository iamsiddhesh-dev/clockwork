# adr-0010: slow work answers 202, a job does it, the screen follows the run

status: accepted · date: 2026-12-22

## context
eight clicks still called a model or the network inside the request: fetching leads, checking links, scoring, drafting a pitch, reading github and a portfolio, drafting a quote, logging a client's reply, and the public intake form. the longest held a request for 20 s (`docs/perf/async-routes.md`). a request that long is lost if the connection drops or the serverless function is stopped, nobody sees how far it got, and it cannot take an idempotency key, which needs the whole write in one transaction (adr-0009).

`/kickoff` chained three of these for onboarding. the web app had stopped calling it.

## decision
- **every one of those routes queues a job and answers `202 {run_id}`**, with the same pieces "chase now" already used: `runs.queue_run`, a job kind, the run's events. the web app follows the run for progress, outcome and failure (`lib/use-work.ts`).
- **the route does the cheap checks first.** no profile, a posting that cannot be pitched, a deal that already has a quote: still a 400 or 404 on the click. a refusal found later, inside the job, is a completed run that says why.
- **what a screen needs back is on the run's last step** (`payload.result`): counts, fit scores, a quote's total, the profile read from github.
- **one job at a time for each thing.** the route locks the row the work is about and answers with the run already under way if there is one. the lock on the workspace is `for no key update`.
- **every job is safe to run twice.** pitch, quote and reply look for what an earlier attempt queued, and check again under a lock just before writing. sync and verify write the same rows again. import saves nothing.
- **scoring is one job that resumes.** it writes down which postings it chose, then scores them five at a time, saving each batch. run again, it scores what is left of the same choice.
- **an agent run was retried from the top.** its tools find what was already written, so nothing was written twice, but the model calls were paid for again. since [adr-0012](0012-agent-loop.md) a retried run carries on from its saved transcript instead.
- **the intake form saves the message, the deal and the job in one transaction.** the sender is told it arrived, which is now true however long the model takes, or whether it answers at all.
- **`/kickoff` is deleted.** onboarding calls the steps one by one and shows each.

## rejected alternatives
- **a scoring job per batch, run in parallel.** it was the plan. scoring already pauses between batches to stay inside 8,000 tokens a minute, so parallel batches would only hit that limit and retry. it also needs a step to notice that the last batch is done.
- **a result column on the run, or a table of results.** a migration for something a screen reads once, seconds later. the run's steps are already kept and already streamed.
- **keeping `/kickoff` as one long job.** nothing calls it, and it would be a second copy of the onboarding order.
- **`for update` on the workspace row.** it deadlocks: claiming an idempotency key takes a key share on that row, so two clicks at once each hold one and each wait for the other.
- **server push from the request** (holding it open and streaming). it keeps the thing to be removed, a request that lasts as long as the model does.

## consequences
- the routes answer in 20 to 40 ms and make 9 to 12 database round trips, down from 16 to 85.
- the work does not get faster. a queued job also waits to be picked up: about 0.1 s locally, about 0.8 s on the hosted app (adr-0009's measurements).
- the worker is now needed for these clicks. with none running, the screen says the work is taking longer than usual and the job waits.
- all of them share the "someone is waiting" priority with delivering an approved message. the local worker has two lanes for it, so two long jobs at once can delay a delivery. on the hosted app each queued job triggers its own call.
- `POST /runs`, which runs the orchestrator on a prompt, is a job too. nothing in the web app calls it.
- `POST /clock/advance`, the demo's time travel, still runs due jobs inside its request.
