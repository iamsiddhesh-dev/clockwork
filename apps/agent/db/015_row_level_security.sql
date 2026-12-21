-- Clockwork — migration 015: row level security for the api's own queries
--
-- Until now the api connected as the table owner, which row level security
-- does not apply to, and a workspace saw only its own rows because every
-- query in repo/ says `where user_id = ...`. One forgotten `where` would have
-- read every workspace. From here on a signed-in request runs inside a
-- transaction as `clockwork_user`, with the caller's token claims set, and
-- postgres itself hides every row whose user_id is not the caller's
-- (docs/adr/0007-row-level-security.md).
--
-- Why a role of our own and not supabase's `authenticated`: supabase's data
-- api (PostgREST) also runs as `authenticated` for anyone holding a user
-- token. A policy for `authenticated` would let each user read and write
-- their own rows there directly, around every check the api makes (approval
-- status, quote before invoice). `clockwork_user` is a role PostgREST never
-- switches to, so the policies below open nothing outside the api, and
-- `anon` and `authenticated` lose their table grants altogether.
--
-- The scheduler's cross-workspace query, workspace deletion and migrations
-- run as the connecting role (the table owner), which bypasses row level
-- security as before.

-- ── auth.uid() on plain postgres ────────────────────────────────────────
-- infra/init-roles.sql used to stub it as null. Supabase's own reads the
-- token claims; make a local stub do the same. Supabase's is left alone.
do $$
begin
  if position('request.jwt.claim' in pg_get_functiondef('auth.uid'::regproc)) = 0 then
    create or replace function auth.uid() returns uuid language sql stable as $f$
      select coalesce(
        nullif(current_setting('request.jwt.claim.sub', true), ''),
        (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub')
      )::uuid
    $f$;
    grant usage on schema auth to authenticated;
  end if;
end $$;

-- ── the role ────────────────────────────────────────────────────────────
do $$
begin
  if not exists (select from pg_roles where rolname = 'clockwork_user') then
    create role clockwork_user nologin;
  end if;
end $$;
-- The connecting role switches to it with `set local role`.
grant clockwork_user to current_user;
-- For auth.uid(): supabase grants `authenticated` the use of its auth schema.
-- No policy names `authenticated`, so this membership grants no rows.
grant authenticated to clockwork_user;

grant usage on schema public to clockwork_user;
grant select, insert, update, delete on
  account, profile, thread, message, deal, agent_run, agent_event, approval,
  task, token_ledger, app_setting, source, opportunity, quote, invoice
  to clockwork_user;

-- ── nothing for the data api ────────────────────────────────────────────
revoke all on all tables in schema public from anon, authenticated;
-- Supabase grants both roles everything on each new table by default.
-- A new table gets its grants here, from a migration, or not at all.
alter default privileges in schema public revoke all on tables from anon, authenticated;
alter table schema_migrations enable row level security;

-- ── policies ────────────────────────────────────────────────────────────
-- `(select auth.uid())` is worked out once per statement rather than once
-- per row, and the user_id indexes still apply.
create policy account_own_row on account
  for all to clockwork_user
  using (id = (select auth.uid()))
  with check (id = (select auth.uid()));

do $$
declare
  t text;
begin
  foreach t in array array[
    'profile', 'thread', 'message', 'deal', 'agent_run', 'agent_event',
    'approval', 'task', 'token_ledger', 'app_setting', 'source',
    'opportunity', 'quote', 'invoice'
  ]
  loop
    execute format(
      'create policy %I on %I for all to clockwork_user '
      'using (user_id = (select auth.uid())) '
      'with check (user_id = (select auth.uid()))',
      t || '_own_rows', t
    );
  end loop;
end $$;
