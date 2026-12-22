# approve and chase: round trips, latency, and time to done

date: 2026-12-22. before is `a7f7922`. after adds the outbox, idempotency keys and the 202 routes (docs/adr/0009-idempotent-writes.md).

## the routes
`scripts/measure_writes.py`, 20 requests per action, api in process against local postgres in docker on windows, model call faked to answer at once. both runs back to back on the same database. after, every request carries an `Idempotency-Key`, as the web app's do.

| action | round trips before | after | p50 before | after | p95 before | after |
|---|---|---|---|---|---|---|
| approve reply | 18 | 12 | 41 ms | 29 ms | 58 | 34 |
| approve quote | 22 | 16 | 42 ms | 33 ms | 89 | 38 |
| approve invoice | 22 | 16 | 68 ms | 32 ms | 99 | 35 |
| reject | 14 | 10 | 37 ms | 24 ms | 81 | 27 |
| accept quote | 6 | 8 | 20 ms | 18 ms | 30 | 28 |
| invoice paid | 8 | 10 | 18 ms | 20 ms | 24 | 34 |
| chase now, without the model | 25 | 9 | 60 ms | 22 ms | 123 | 34 |

- a key costs two round trips: the claim and the saved answer. that is all of the change in "accept quote" and "invoice paid".
- approve and reject dropped because the run and its step are now written in the same transaction instead of three blocks of their own.
- the round trips are the number to trust. an earlier "before" run, just after docker started, gave p50s up to twice as high with the same counts.

## the worker's half
| job | round trips | p50 | p95 |
|---|---|---|---|
| deliver a letter | 12 | 23 ms | 33 |
| chase an invoice, without the model | 22 | 38 ms | 48 |

approve plus its delivery is 24 to 28 round trips against 18 to 22, with 12 to 16 of them while someone waits.

a drain with nothing due is 8 round trips against 5: the reap is now a transaction, and expired keys are cleaned up. with 3 follow-ups due it is 47 against 44.

## in a browser, local stack
| | |
|---|---|
| chase now: request answered, then the run | the run took 14.3 s on a cold worker: 1.2 s in the model, most of the rest importing litellm. before, the request was held for all of it |
| approve, queued to picked up (NOTIFY) | 0.14 s |
| approve, picked up to delivered | 0.21 s |
| approve with its first response dropped, click to "Sent" on screen | 1.1 s, of which 0.7 s is the client's wait before retrying. one key, two requests (178 ms, then 22 ms for the replay), one message |

## not measured
- anything hosted: how soon the pg_net trigger gets a job picked up on vercel, and how much of that is a cold start. the baseline to beat is approve at 1.1 to 2.1 s (`baseline.md`).
