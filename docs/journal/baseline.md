# baseline: safety net and first numbers

## problem
the hackathon build has never been tested end to end, has no ci, applies its sql by hand in the supabase editor, and has no numbers to improve against.

## measurement
- 160 unit tests pass in 0.015s. they import pydantic and litellm, so "standard library only" in the readme is wrong.
- ruff with the project config: 10 import-order fixes, then clean.
- mypy on `src`: 442 errors in 21 files. recorded as the starting count; ci reports it without failing.
- web: eslint clean. `tsc --noEmit` fails until `next typegen` runs, because `PageProps` and `LayoutProps` are generated types.

## breaks found
1. migrations 001-005 reference supabase's `auth.users` and `auth.uid()`; they fail on plain postgres. local and ci databases now get a stub auth schema and the three supabase roles (`infra/init-roles.sql`). 006 removes the dependency.
2. the api image has no postgres driver, so the migration runner runs in its own small container.

## decisions
- migration runner applies `db/*.sql` once each and records a checksum; a changed applied file is an error.
- compose stands in for supabase with postgrest behind nginx on `/rest/v1`, so the unchanged supabase client works locally. it goes away when the api talks to postgres directly.
- see adr-0001 for hosting.

## result
so far: ci workflow, migration runner (verified: applies 10 files, second run says up to date), compose db + migrate + rest + gateway running.

## lesson
a database that was only ever built by pasting sql into a hosted editor hides assumptions about what the host provides.


## update: demo flow against the mumbai supabase project
- migrations applied to a new supabase project in ap-south-1 (the old us project was slow from here).
- break 3: `get_model` never passed the groq key to litellm. settings reads `.env` but does not export it, so a local run failed every model call with "invalid api key" while vercel (real env vars) worked. fixed by passing `client_args={"api_key": ...}`.
- break 4: the migration password had `@` and `%`, which break the connection url; it must be percent-encoded.
- finding: kickoff scores only the 6 newest postings, so a generic profile gets no pitch (best fits were 5-25, threshold is 60). not a crash; to revisit with the model call work.
- measured so far (mumbai, local api): create account 2-3s, save profile 0.2s, kickoff 60-91s, list routes 0.05-0.15s, overview 0.5s, pitch 13s, approve 1.1s. approve delivers via a stub until real email is built.
- scoring failed on 5 of 12 in one batch (likely groq rate limits); not yet confirmed.

## update: flow finished, baseline taken (2026-12-20)
- the rest of the flow works: client reply, drafted answer, quote, accept, invoice, clock advance, drafted payment reminder. all sends are stubs until real email is built.
- break 5: stopping the api mid-request leaves the agent run at `running` for good. nothing recovers it. to be fixed by durable jobs.
- break 6: scripts printing model text crash on a windows cp1252 console; they now force utf-8.
- numbers are in `docs/perf/baseline.md`. the two that stand out: `/overview` makes 17 database calls, and a cold api takes over 6s to answer anything.
- vercel functions pinned to `bom1`, next to the database. effect not measured until deployed.
