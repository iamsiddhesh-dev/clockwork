# a faster-looking port that would have been slower

## problem
writes went to postgres directly, everything else still went through the rest client: 88 queries in two styles. the overview read every row of six tables to count them in python.

## measurement
45 tests of what each read route and background job returns were written first, against the old code. 43 passed. the other two found bugs nobody had reported: a page past the end of a list returned 500, and so did a search containing a comma or a bracket.

## options
- translate query for query: simple, but keeps a round trip per query.
- add up in sql, one connection per route.
- cache the totals in a table: fast to read, and another thing to keep correct.

## decision
the second. all sql moved into `repo/`, a test fails on a query sent from anywhere else or a repo function without a `user_id`, and supabase-py, postgrest and nginx are gone.

## result
`/overview` went from 18 round trips to 9 and `/summary` from 8 to 4. against supabase, `/overview` p95 fell from 745 ms to 121 ms and `/summary` from 282 ms to 158 ms (`docs/perf/reads.md`). the same tests pass, including the two that failed.

## what needed care
1. **the first cut was a regression.** local latency fell from 60 ms to 8 ms, which looked like success. the round trip count said most routes had gone from 2 to 4: the pool tested the connection on every checkout, and a request checks out twice. the local gateway was slow enough to hide it (adr-0004).
2. **the counter was wrong too.** it counted `commit()` on a connection with no transaction, which sends nothing. the server's statement log settled it. the write counts in `transactions.md` had the same error.
3. **a mock left a dead connection behind.** a test faked the connection check while another test's killed connection was still in the pool. the fake passed it, and an unrelated test failed later.
4. **indexes picked by guess did not survive.** three of the first draft showed no difference in `explain analyze` and were dropped. two that did were foreign keys nobody queries by: deleting a workspace spent 4.5 of 4.8 seconds checking them.
5. **a sort that starved new rows.** link checking took the oldest checks first, with never-checked postings last. past 120 checked postings, a new one was never reached.

## lesson
- count round trips, not only milliseconds, when the test database is not where production's is.
- check the measuring tool against a second source before believing it.
