# baseline

date: 2026-12-20. api and web run on a windows 10 laptop in india; database is supabase in ap-south-1 (mumbai). nothing here is measured on vercel.

## api routes, warm
in process via `scripts/baseline.py`, seeded demo workspace, 30 requests per route.

| route | db calls | p50 ms | p95 ms |
|---|---|---|---|
| /health | 0 | 3 | 3 |
| /accounts/me | 2 | 62 | 105 |
| /profile | 2 | 60 | 330 |
| /clock | 2 | 60 | 219 |
| /summary | 7 | 200 | 427 |
| /overview | 17 | 452 | 782 |
| /opportunities | 2 | 71 | 295 |
| /opportunities/stats | 5 | 154 | 371 |
| /approvals | 2 | 59 | 85 |
| /threads | 2 | 66 | 334 |
| /deals | 2 | 59 | 77 |
| /quotes | 2 | 63 | 313 |
| /invoices | 2 | 61 | 111 |
| /runs | 2 | 59 | 109 |

each db call costs about 30ms, so route latency is mostly round-trip count.

## cold start
5 fresh uvicorn processes.

| step | range |
|---|---|
| process start to first /health | 6.3 to 7.0s |
| first /overview | 2.2 to 2.4s |
| next /overview | 0.9 to 1.7s |

import time (`python -X importtime`): `clockwork.api` 6.2s, of which `strands` 3.8s. the first model call also imports `strands.models.litellm`: 14 to 31s over two runs, nearly all `litellm`.

## pages
lighthouse 12, default mobile throttling, production build (`next start`), one run each.

| page | score | fcp | lcp | tbt | cls | server response |
|---|---|---|---|---|---|---|
| overview | 75 | 1.0s | 3.1s | 710ms | 0 | 520ms |
| opportunities | 72 | 0.8s | 2.8s | 1090ms | 0 | 40ms |
| approvals | 76 | 0.8s | 2.8s | 800ms | 0 | 60ms |

inp needs real interaction and is not measured; total blocking time stands in for it.

## llm usage per flow
from `token_ledger`, one demo run (2026-12-12 and 2026-12-20). a row is one agent invocation, which may contain several model requests, so these are invocation counts.

| flow | invocations | input tokens | output tokens |
|---|---|---|---|
| kickoff scoring (5 postings scored) | 5 | 11,812 | 1,925 |
| manual rescore (7 scored, 5 failed) | 7 | 13,563 | 2,006 |
| pitch | 1 | 1,584 | 1,270 |
| client reply (two messages, the first cut off) | 4 | 10,965 | 1,960 |
| quote | 1 | 1,474 | 799 |
| scheduled ticks (two follow-ups, one chase) | 4 | 19,341 | 1,815 |
| total | 22 | 58,739 | 9,775 |

## end-to-end timings
| step | time |
|---|---|
| kickoff | 60 to 91s |
| pitch | 13s |
| client reply to draft | 27s |
| approve | 1.1 to 2.1s |
| invoice draft | 1.4s |
| clock advance firing due tasks | 67s |

## not measured
- anything on vercel: cold start and route latency there.
- inp.
- model requests per invocation.
