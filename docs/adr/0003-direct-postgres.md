# adr-0003: a direct postgres pool for writes that belong together

status: accepted · date: 2026-12-21

## context
every query went through supabase's rest client (postgrest), which sends one statement per http request. approving a quote was five separate writes, then a sixth to say it had worked. a failure between two of them left the earlier ones in place. there was also no way to hold a row while deciding: six simultaneous approve requests sent the message five times.

filtering by workspace was left to each call site, and some missed it.

## decision
- psycopg 3 with `psycopg_pool`, sync, opened on first use. `db.transaction()` for writes that belong together, `db.connection()` for one statement.
- sql lives in `repo/`, one module per table. the first argument is the connection, `user_id` is a required keyword, and an update that matches no row raises.
- an approval and everything it does is one transaction, with the approval row locked first. if it fails, the approval stays `pending`.
- transactions that need several rows lock them in one documented order (`repo/__init__.py`).
- deployed instances connect through supabase's pooler in transaction mode, port 6543.

## the pooler gotcha
in transaction mode each transaction can run on a different server connection. psycopg prepares a statement on the server after its fifth use, and the next use may reach a server connection that never saw it, failing with "prepared statement does not exist". it only shows up on warm instances after a few requests. `prepare_threshold=None` turns it off, and a test checks nothing is prepared.

the same rule excludes session settings, session advisory locks, temporary tables and `listen`.

## rejected alternatives
- postgres functions called over rest: atomic, but the approval logic would move into migrations, away from the code and tests that use it.
- session mode (port 5432): allows prepared statements, but each client holds a server connection for as long as it stays connected, and every warm serverless instance is a client.
- asyncpg or psycopg async: the routes and the agent tools are synchronous.
- sqlalchemy: an orm and its session lifecycle for under 40 short statements.
- marking a failed approval `failed`, as before: that made sense when half of it might have happened. now nothing has, and `failed` had no way back.
- an ambient "current transaction": passing the connection shows which writes are atomic in the function signature.

## consequences
- two data paths exist until the remaining queries move. the pool returns ids, numbers and timestamps in the rest client's types, and a test compares the two.
- small writes cost more round trips than before (connection check, begin, commit).
- a nested `connection()` inside `transaction()` takes a second connection and can exhaust the pool. helpers that read inside a transaction accept the connection.
- the role still bypasses row level security. the required `user_id` is the only wall between workspaces until policies exist.
- `DATABASE_URL` is now required; the api does not start without it.
