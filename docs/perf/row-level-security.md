# row level security: what running as the workspace costs

date: 2026-12-21. before is the api as the table owner in autocommit. after is every block run as `clockwork_user` inside a transaction (docs/adr/0007-row-level-security.md).

## one block, four ways
`scope_cost` (a scratch script, not kept): one small read, 60 times on the hosted database from a laptop in india (supabase ap-south-1, transaction pooler), 300 times on local postgres in docker. every variant but the first rolls back at the end.

| how | hosted p50 | p95 | local p50 | p95 |
|---|---|---|---|---|
| autocommit read (before) | 10.8 ms | 14.4 | 0.9 ms | 1.3 |
| begin, set role, set claims, read, end: one statement each | 55.6 | 62.1 | 4.3 | 5.8 |
| begin and both settings in one message, read, end (chosen) | 33.4 | 40.1 | 2.4 | 3.3 |
| begin, settings and read pipelined, end | 23.8 | 29.2 | 52.2 | 56.2 |

one round trip from the laptop is about 11 ms. the chosen way adds two (begin, commit) to a read and none to a write transaction, which had them already. pipelining saves one more on the hosted database but takes 52 ms on local windows, every time; not chased.

## per route
`scripts/baseline.py`, api in process, local postgres, a seeded demo workspace, 40 to 60 requests per route after warm-up. after is two runs.

| route | round trips before | first version | after | p50 before | after |
|---|---|---|---|---|---|
| /accounts/me | 2 | 6 | 4 | 7 ms | 9 – 12 ms |
| /profile, /clock, /approvals, /threads, /deals, /quotes, /invoices, /runs, /sources | 2 | 6 | 4 | 6 – 7 | 8 – 10 |
| /opportunities | 2 | 6 | 4 | 12 | 10 – 13 |
| /opportunities/stats | 3 | 9 | 5 | 7 | 10 – 11 |
| /summary | 4 | 8 | 6 | 10 | 11 – 12 |
| /overview | 9 | 13 | 11 | 18 | 19 |
| /search | 7 | 11 | 9 | 14 | 15 – 17 |

- the first version opened the per-request workspace check as an ordinary block: three round trips before the route had read anything. sent as one message (`db.run_alone`) it is one again.
- `/opportunities/stats` read its sources and its counts in two blocks; they now share one.
- what is left is two round trips per block a route opens. on a laptop against the hosted database that is about 22 ms a request; locally, 2 to 3 ms.

## not measured
- on vercel, where the api and the database are in the same region (bom1, ap-south-1) and a round trip costs far less. the migrations are not applied there yet.
