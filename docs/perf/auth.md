# sign-in: token checks and the demo seed

date: 2026-12-21. before is the account-id header, after is a supabase access token checked against the project's published key (docs/adr/0006-supabase-sign-in.md).

## cost per request
api in process on a windows 10 laptop, local postgres in docker. `GET /clock` (the token check, the workspace lookup, one small read), 500 requests after 20 warm-up, three runs each.

| | p50 ms | p95 ms |
|---|---|---|
| before: account id header | 7.9 – 8.9 | 9.5 – 12.0 |
| after: es256 token | 8.9 – 9.4 | 11.4 – 13.0 |

the token check alone (`auth.verify`, 5000 calls): p50 0.17 ms, p95 0.34 ms. the difference between the two rows is mostly run-to-run noise. the round trips per request did not change: one statement checks the workspace and notes the visit, as before.

## fetching the keys
the keys are fetched once per process, then kept. from this laptop to the supabase project, 10 fetches: min 55 ms, median 258 ms, max 598 ms. a cold serverless instance pays this once, on its first signed-in request. a token naming a key we do not have makes us fetch again at most once a minute, so made-up key ids cannot each cost a fetch (tested).

## the demo seed (`POST /demo`)
in process against the supabase database (ap-south-1, transaction pooler), 5 throwaway anonymous workspaces, each deleted afterwards.

| | p50 ms | min | max |
|---|---|---|---|
| one insert at a time (30 round trips) | 405 | 369 | 594 |
| pipelined, ids made in python | 122 | 113 | 234 |

locally the first version took 68 ms. the inserts did not depend on each other except through ids the server made; making the ids in python lets psycopg's pipeline send them together. `wire.py` counts statements inside a pipeline as it counts any other, so its count (35) is not the round trips here; the wall time is the measure.

the whole click in a browser, once: production build of the web app and the api on this laptop, local postgres, supabase's hosted auth for the anonymous sign-in. 2.3 s from the click to the overview url; its data had loaded by the next check, 3 s later (not timed more closely). one sample on a cold local server; worth timing again on the deployed apps.

## on the deployed apps
2026-12-21, after deploying: the web app and the api on vercel, the database and auth on supabase. one click on "try the demo" took 2.9 s to the overview url, with the seeded numbers already on the page (rendered on the server). one sample.
