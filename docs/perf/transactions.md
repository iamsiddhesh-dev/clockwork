# write routes: rest calls against one transaction

date: 2026-12-21. `scripts/measure_writes.py`, 20 requests per action, api in process on a laptop in india, database is supabase in ap-south-1. before is the rest client. after is the pool through the transaction pooler (port 6543). the two were run one after the other, not at the same time.

| action | round trips before | after | p50 before | after | p95 before | after |
|---|---|---|---|---|---|---|
| approve reply | 11 | 15 | 339 ms | 218 ms | 447 ms | 260 ms |
| approve quote | 15 | 19 | 464 ms | 255 ms | 548 ms | 286 ms |
| approve invoice | 16 | 19 | 502 ms | 258 ms | 772 ms | 308 ms |
| reject | 7 | 11 | 222 ms | 191 ms | 441 ms | 244 ms |
| accept quote | 4 | 8 | 129 ms | 95 ms | 155 ms | 353 ms |
| invoice paid | 6 | 10 | 189 ms | 110 ms | 301 ms | 131 ms |

a first pass gave similar medians after the change (228, 263, 262, 192, 92, 116 ms). in the first pass before the change, one of 20 invoice approvals failed part way on a dropped connection.

## correction, 2026-12-21
the "after" round trip counts above are too high. the script counted a `commit()` on each connection returned to the pool, which sends nothing. the latencies are unaffected. current counts are in `reads.md`.

## reading it
- there are more round trips, not fewer: the connection check, `begin` and `commit` are each one. they are cheaper than an http request through the rest gateway.
- with 20 samples p95 is close to the slowest request. "accept quote" after is one slow outlier; its first pass was 109 ms.
- what is left of an approval is mostly the run record, still written over rest: five or so requests outside the transaction.

## not measured
- anything on vercel, where the database is in the same region and a round trip costs far less.
- read routes. they did not change.
