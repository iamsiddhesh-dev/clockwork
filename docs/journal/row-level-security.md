# the database keeps workspaces apart, not just the where clause

## problem
every query in `repo/` names the workspace in its `where`, and a test checks that each function takes a `user_id`. but the api connected as the owner of the tables, which row level security ignores. a single query that forgot its `where` would have returned every workspace's rows, and the only defence was code review. supabase also gave its `anon` and `authenticated` roles every privilege on every table; only the absence of policies kept a user's token out of supabase's data api.

## measurement
first, tests that send sql with no `where` as a workspace and expect to see only that workspace's rows, check that every table has row level security and a policy, and that only the api's role holds grants. against the old schema all of them failed. then the round trips per route (2 for a typical route) and the cost of one block each way on the hosted database: an autocommit read 10.8 ms from a laptop, the same read as a workspace in a transaction 33.4 ms (`docs/perf/row-level-security.md`).

## options
- policies for supabase's `authenticated` role, or for a role of our own that the data api never uses.
- a block with no scope runs as the owner (fail open), or is refused (fail closed).
- role and claims per session, per request, or per block.
- three ways to send the setup: one statement each, one message, or pipelined.

## decision
a role of our own, `clockwork_user`, with one policy per table; `anon` and `authenticated` get nothing. every block runs in a scope: a workspace (a transaction as `clockwork_user` with the caller's claims) or the service (the owner), and a block with neither is refused. only the scheduler's cross-workspace search and workspace deletion run as the service, and a test holds that list (adr-0007).

## result
- 321 tests pass, 16 of them new: sql with no `where`, the catalog of tables, policies and grants, a real request and the intake form each running as their workspace, the one-message check, and a test that only two functions use the service scope.
- a typical route went from 2 round trips to 4, 2 to 3 ms locally. the migrations were tried on the hosted database inside a transaction that was rolled back: the role, the grants and the policies apply there, and `anon` and `authenticated` are refused.

## what needed care
1. **failing closed found the paths.** with no scope refused, 143 tests failed at once, and each failure was a place that reached the database: the sign-in check, the demo seed, the intake form, the scheduler, test helpers on new threads. with fail-open none of them would have shown.
2. **a sync dependency cannot set the request's scope.** fastapi runs a sync dependency on a worker thread with a copy of the context, so a scope set there never reaches the route. the sign-in dependency is async and sends its query to a thread itself.
3. **a key unique across workspaces is a leak.** `task.idempotency_key` was unique over every workspace. once row level security applied, arming a task whose key another workspace held was refused with an error, where it used to match nothing, so the answer told one workspace about another's row. keys are now unique per workspace.
4. **the first version cost three round trips more per request.** the workspace check every request starts with became a block of its own: begin, the check, commit. sent as one message it is one round trip again.
5. **commit hides a failure.** if a statement fails and the error is caught inside the block, `commit` rolls back without an error. the block checks for an aborted transaction and raises instead.

## lesson
- make the safe default the only default: a scope that must be named can be checked, one that falls back cannot.
- row level security changes what a unique constraint means. a constraint wider than a tenant is a way to learn about other tenants.
