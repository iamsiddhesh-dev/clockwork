# read routes: rest client against the pool

date: 2026-12-21. before is the rest client, run from a copy of the previous commit. after is the pool.

## latency against supabase
api in process on a windows 10 laptop in india, database is supabase in ap-south-1, the pool through the transaction pooler (port 6543). `scripts/baseline.py`, 30 requests per route, old and then new against one throwaway seeded workspace, a minute apart. "first baseline" is `baseline.md`, a day earlier on a workspace with more history.

| route | p50 before | p50 after | p95 before | p95 after | p95 first baseline |
|---|---|---|---|---|---|
| /accounts/me | 83 | 25 | 371 | 36 | 105 |
| /profile | 93 | 26 | 147 | 31 | 330 |
| /clock | 68 | 27 | 123 | 32 | 219 |
| /summary | 239 | 51 | 282 | 158 | 427 |
| /overview | 550 | 113 | 745 | 121 | 782 |
| /opportunities | 79 | 33 | 114 | 42 | 295 |
| /opportunities/stats | 260 | 41 | 780 | 51 | 371 |
| /approvals | 72 | 26 | 97 | 30 | 85 |
| /threads | 71 | 26 | 119 | 35 | 334 |
| /deals | 71 | 26 | 87 | 32 | 77 |
| /quotes | 74 | 29 | 215 | 174 | 313 |
| /invoices | 71 | 27 | 101 | 31 | 111 |
| /runs | 100 | 28 | 255 | 34 | 109 |
| /sources | 93 | 27 | 130 | 130 | – |
| /search | 264 | 87 | 296 | 194 | – |

times in milliseconds. with 30 samples p95 is close to the slowest request, so single outliers show. a direct round trip costs about 13 ms from here, a rest call about 35 ms.

## round trips per request
the same counts came out against supabase and against postgres in docker.

`scripts/baseline.py`, seeded demo workspace with three sources, 30 requests per route.

| route | before | after | first cut, testing every checkout |
|---|---|---|---|
| /accounts/me | 2 | 2 | 4 |
| /profile | 2 | 2 | 4 |
| /clock | 3 | 2 | 4 |
| /summary | 8 | 4 | 6 |
| /overview | 18 | 9 | 11 |
| /opportunities | 2 | 2 | 4 |
| /opportunities/stats | 7 | 3 | 6 |
| /approvals, /threads, /deals, /quotes, /invoices, /runs, /sources | 2 | 2 | 4 |
| /search | 7 | 7 | 9 |

`scripts/measure_writes.py`, 20 requests per action.

| action | before | after |
|---|---|---|
| approve reply | 13 | 10 |
| approve quote | 17 | 14 |
| approve invoice | 17 | 14 |
| reject | 10 | 8 |
| accept quote | 7 | 6 |
| invoice paid | 9 | 8 |

a request arriving after more than 5 seconds of quiet adds one (adr-0004). the counter was checked against the postgres statement log for one reject.

## query time, with and without the new indexes
`scripts/explain_reads.py`: a throwaway database with one busy workspace (30,000 events, 4,000 postings, 3,000 runs, 1,000 threads) among 200 quiet ones. `explain analyze`, median of 7, milliseconds.

| query | before | after |
|---|---|---|
| activity feed | 19.13 | 0.04 |
| usage per tool | 15.40 | 0.27 |
| recent runs | 1.98 | 0.10 |
| search runs | 2.15 | 0.14 |
| daily costs | 2.61 | 0.95 |
| decided approvals | 0.95 | 0.07 |
| runs page | 1.90 | 0.61 |
| threads page | 0.63 | 0.24 |
| deals page | 0.69 | 0.27 |
| summary counts | 1.57 | 0.62 |
| due tasks, all workspaces | 0.37 | 0.09 |
| delete the workspace | 4792 | 239 |

unchanged within noise: the pipeline totals, the opportunities list and counts, quotes, invoices, lookups by id. times under a few milliseconds vary by 2x between runs here.

slower: closed deals, 0.40 to 0.74 ms. it used the dropped index on `deal (user_id)` and now scans the table.

slowest, and not helped by these indexes: searching posting bodies (about 50 ms) and message bodies (about 15 ms), which `ilike '%…%'` cannot use a b-tree for. a trigram index is the fix if it starts to matter.

left out for lack of evidence: indexes on `profile (user_id)`, `opportunity (source_id)` and `invoice (quote_id)`. the last would save about 25 ms of a 200 ms account deletion.

## not measured
- anything on vercel, where the database is in the same region and a round trip costs far less.
- write routes against supabase since the reads moved.
- cold start. dropping the supabase client removed 12 packages, but import time was not re-timed.

## the score button's count

2026-12-22. `GET /opportunities/stats` now also says how many postings scoring would still send to the model, so it reads up to 200 unscored ones and runs the pre-filter over them. local postgres, api in process, 200 postings of 2,000 characters, 15 requests.

| 200 unscored | p50 | round trips |
|---|---|---|
| first version | 1,276 ms | 7 |
| plain substring test before each pattern | 43 ms | 7 |

the pre-filter's pattern opens with a lookbehind, so python tried it at every character for every skill. with nothing unscored the route takes 16 ms.
