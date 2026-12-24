# auth and row level security

who is asking, and how the database makes sure they only see their own rows. code: `auth.py`, `db.py`, `db/014_*.sql`, `db/015_*.sql`, `db/027_*.sql`, and in the web app `proxy.ts` and `supabase-server.ts`. decisions: [adr-0003](../adr/0003-direct-postgres.md), [adr-0006](../adr/0006-supabase-sign-in.md), [adr-0007](../adr/0007-row-level-security.md).

## signing in
supabase auth sends a magic link, or makes an anonymous user for the demo. every auth call is made by the next.js server, so the session lives in httpOnly cookies that scripts on the page cannot read.

the browser calls the api on another origin, so it needs a token of its own. it asks `/auth/token` on its own origin, gets an access token good for at most an hour, and keeps it in memory.

```mermaid
sequenceDiagram
    participant B as browser
    participant N as next.js server
    participant S as supabase auth
    participant A as api
    participant P as postgres
    B->>N: GET /auth/token (cookie)
    N->>S: refresh the session if it is due
    N-->>B: access token
    B->>A: request, bearer token
    A->>A: check signature, issuer, audience, expiry
    A->>P: does this workspace exist?
    A->>P: begin, become clockwork_user, set the claims
    A->>P: the query
    P-->>A: only this workspace's rows
```

the api checks tokens itself, against supabase's public keys, and calls nobody per request. it accepts only ES256 and RS256. the keys are cached, and an unknown key id fetches them again at most once a minute.

the token's `sub` is the account's id and the `user_id` on every row. a valid token with no workspace gets `401`, except on the two routes that make one.

### routes without a token

| route | what guards it |
|---|---|
| `/health` | nothing. it says it is up |
| `/docs`, `/redoc`, `/openapi.json` | nothing. fastapi's list of the routes, which is public in this repo anyway |
| `/intake/{user}` | size, sender and workspace limits, turnstile |
| `/stop/{user}/{letter}` | the opt-out link in an email. both ids must match a letter. it shows the freelancer's name and the client's address, and can only stop further mail |
| `/internal/worker/drain` | a shared secret. without one set, the route is off |

## two locks on every row
**in the api,** a connection must say whose it is. asking for one with no workspace set raises `NoScope`. every query also filters by `user_id`.

**in postgres,** row level security checks again. each transaction opens with this:

```sql
begin;
select set_config('role', 'clockwork_user', true),
       set_config('request.jwt.claims', '{"sub": "<workspace id>"}', true);
```

every table that belongs to a workspace has the policy `user_id = (select auth.uid())` (on `account` the column is `id`). so a query that forgets its filter returns this workspace's rows, and not everyone's.

both settings last only for the transaction. that is what makes it safe on supabase's transaction pooler, where the next transaction on the same connection may be someone else's. for the same reason there are no prepared statements and no session state.

## the roles

| role | can |
|---|---|
| `clockwork_user` | read and write one workspace's rows. it cannot log in. the api switches to it |
| the table owner | skip the policies. used for work that belongs to no workspace |
| `anon`, `authenticated` | nothing. supabase's public api can reach no table |

`clockwork_user` is a role of its own because granting tables to supabase's `authenticated` would also open them to the public rest api.

`as_service` runs as the owner. it is needed to lease the next job of any workspace, to count model allowances, to limit strangers and demos, and for the owner's ops page. a test holds the list of the 12 functions that may use it, and fails when another one does.

four tables have no policy and no grants, because they belong to no workspace: `schema_migrations`, `llm_budget`, `llm_bucket` and `ops_tally`.

## live updates
a page joins the private realtime channel `user:<id>`, and a policy on `realtime.messages` lets a user join only their own. messages carry a table's name and nothing else, so the data still comes through the api and both locks.

## leaving
deleting an account removes its row, everything that hangs from it, and the auth user, in one transaction. a token still in a browser is refused from then on, because its workspace no longer exists.

a demo nobody has opened for 30 days goes the same way. the worker's upkeep deletes it, unless its sign-in has an email ([adr-0028](../adr/0028-idle-demos.md)).

## numbers
from [measurements](../measurements.md#what-row-level-security-costs).

- switching role adds two round trips to a read and none to a write that already had a transaction. on local postgres that is 2 to 3 ms a request.

## limits
- foreign keys are checked without policies. a row could name another workspace's id, so the repo functions check who owns it before writing.
- a visitor who signed in to the demo and never got a workspace stays in supabase's list of users. only demos with a workspace are cleaned up.
- whoever holds the database password holds everything. row level security guards against our own mistakes, not against that.
