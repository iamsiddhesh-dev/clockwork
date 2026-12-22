# adr-0009: writes that are safe to repeat, and an outbox

status: accepted · date: 2026-12-22

## context
the web client never retried a write. a POST that times out may still have happened, and sending it again could approve something twice, so one dropped response left the person looking at an error for work that was done. "chase now" held its request open for the whole model call (14.3 s on a cold worker, 1.2 s of it the model). approving recorded the message as sent in the same breath as deciding, which leaves nowhere to put a real send: an email api call cannot be rolled back with the transaction around it.

measured first: approving makes no model call. it is 18 to 22 round trips, all database, more than half of them the run record written outside the transaction (`docs/perf/idempotent-writes.md`).

## decision
- **idempotency-key.** a write may carry the header. the key is claimed, the work done and the answer saved in one transaction (`clockwork/idempotency.py`). a repeat gets the saved answer with `Idempotency-Replayed: true`. keys are per workspace, kept 24 hours, and refused (422) for a different request. only successes are saved.
- **a duplicate in flight waits.** claiming is an insert, so a second request with the same key blocks on the primary key until the first commits (then it replays) or rolls back (then it does the work).
- **only single-transaction routes take a key.** a route that calls a model or the network first has to become one: open a run, queue a job, answer `202 {run_id}`. chase now does.
- **approve does everything in one transaction, in the request**: the message, the quote or invoice, the deal, the check-in, the run, a letter in the `outbox` and the job that delivers it. the approval is `approved` until the letter is delivered, then `executed`, or `failed`.
- **the letter is a row, not only a job.** jobs are deleted after two weeks and may be attempted many times. the letter is the lasting record, one per approval by a unique constraint, and `approval_id` is not null.
- **a run opened by a route belongs to its job.** every attempt writes to it, and it closes in the transaction that closes the job.
- **a click is not queued behind a long run.** those jobs have priority 10. the local worker has a second lane that takes only them; on the hosted database a trigger calls the api through pg_net when one is queued, and pg_cron stays as the net under it.
- **a payment reminder is checked again at delivery**, and withdrawn if the invoice was settled after the approval.

## rejected alternatives
- **an `in progress` status with a timeout for keys**, answering 409 to a duplicate in flight. it is the usual design and needed when the work is not one transaction. it has a hole: a process that dies after the work commits and before the answer is saved leaves a key that times out, and the retry then does the work twice. here there is nothing to time out.
- **middleware that saves every response.** it runs after the route has committed, which is that same hole.
- **approving as a job.** it was the plan. the work is about 30 ms of database, so a job would add a wait, and a failure would arrive after the card had left the screen, with an approval to put back. only the delivery is slow, or can fail on someone else's account.
- **keys on the routes that still call models in the request** (sync, score, pitch, quote and others). holding a transaction open across a model call would pin a connection and its locks for up to a minute. they get keys when they queue jobs.
- **the job table alone as the outbox.** enqueueing in the transaction already gives the guarantee, but nothing would be left to say what was sent, and nothing in the schema would stop two letters for one approval.
- **leaving the hosted wake-up to pg_cron.** up to 60 s for a click that took 1 to 2 s before.
- **fastapi background tasks for the wake-up.** they depend on the serverless instance staying alive after it has answered.

## consequences
- the client retries keyed writes on network errors and 502/503/504, as it already did reads.
- a keyed write costs two more round trips. approve and reject still cost fewer than before, since the run is now written inside the transaction.
- a duplicate in flight holds a pooled connection while it waits. the transactions are tens of milliseconds, so this is short; it would not be if a route did slow work inside `once`.
- delivery is at least once. nothing is transmitted yet, so it cannot matter yet. a real transport must use the letter's id to recognise a repeat.
- the message shows on the conversation from the moment of approval. if delivery fails for good it is still there, and the approval says failed.
- the hosted wake-up is one more api call per click, on top of the cron.
