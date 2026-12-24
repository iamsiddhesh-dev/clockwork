# adr-0007: row level security on the api's own queries

status: accepted; corrected 2026-12-24 where `as_service` and realtime have changed since · date: 2026-12-21

## context
the api connected as `postgres`, the owner of every table, and row level security does not apply to a table's owner. a workspace saw only its own rows because every function in `repo/` takes a `user_id` and puts it in the `where`. one forgotten `where` would have read every workspace, and nothing in the database would have stopped it.

the tables already had row level security switched on with no policies (migration 006). on supabase, `anon` and `authenticated` held every privilege on every table, so that deny-all was the only thing between a signed-in user's token and supabase's data api (PostgREST).

supabase's pooler runs in transaction mode: session settings do not survive from one transaction to the next, so the role and claims can only be set per transaction.

## decision
- a role of our own, `clockwork_user`, with select, insert, update and delete on the workspace tables. every table gets one policy for it: `user_id = (select auth.uid())`, `id` on `account`. `clockwork_user` is a member of `authenticated` only so that it may call `auth.uid()`; no policy names `authenticated`.
- `anon` and `authenticated` lose every privilege on our tables, and on tables made later by `postgres`.
- `db.py` refuses a block with no scope. `as_user(id)` makes the block a transaction that starts, in one message, with `begin`, `set_config('role', 'clockwork_user', true)` and the token claims. the sign-in dependency binds the caller's id for the rest of the request; an agent run binds its workspace; the public intake form binds the workspace its link names.
- `as_service()` keeps the owner's role, past row level security, for work that spans workspaces or belongs to none. it began with two functions, the search for due tasks and deleting a workspace with its `auth.users` row, and is 12 now: the job queue's upkeep and lease, the model allowances, the limits on the intake form and the demo, and the ops page came later. `AS_SERVICE` in `tests/test_data_access.py` lists them, and the test fails if any other function uses it.
- the per-request workspace check goes as one message (`db.run_alone`): begin, settings, the statement and commit, one round trip.
- `task.idempotency_key` becomes unique per workspace (016). under row level security an upsert that collides with another workspace's key is refused outright, which tells the caller the other row exists.

## rejected alternatives
- policies for supabase's `authenticated`, the usual supabase setup: postgrest runs as `authenticated` for anyone with a user token, so each user could have read and written their own rows there directly, past the api's rules. `app_setting.daily_spend_cap_usd` is one such row: raising it spends the shared free model quota. switching off the data api in the dashboard would also close this, but it is a setting outside the repo that nothing tests.
- no scope means the owner's role (fail open): simpler, but a thread that loses its context would silently skip row level security, and no test would notice. failing closed turned up every such path while the tests ran.
- set the role per session: unsafe behind a transaction pooler.
- one transaction per request: it would stay open across model calls of up to a minute, holding locks and a pooled connection.
- pipeline `begin`, the settings and the first query together: one round trip fewer than the chosen way on the hosted database (24 against 33 ms from a laptop), but 52 ms on local windows against 2.4, and every block's statements would run in pipeline mode, where errors arrive late.
- our own function reading the claims instead of `auth.uid()`: no dependency on supabase's auth schema, but `auth.uid()` is what supabase's other features (realtime) use, and its local stand-in now reads the same claims.

## consequences
- a read block costs two more round trips (begin and commit); a write transaction costs none, since it already had them. a typical signed-in route went from 2 to 4 (docs/perf/row-level-security.md).
- the row level security tests send sql with no `where` as `clockwork_user` and check every table: a new table fails them until it has row level security, its policy and its grants.
- foreign keys are checked past row level security: a row in one workspace may point at an id from another. the repo functions check ownership before linking; composite foreign keys would make the database check it too.
- code that opens a block on a new thread must set a scope there: a new thread starts with none. sync fastapi dependencies run on a worker thread too, which is why the sign-in dependency is async.
- realtime was expected to need a select grant and a policy for `authenticated` on the tables it streams. it does not: it sends only a table's name, and the one policy is on `realtime.messages` (adr-0020).
