-- Clockwork — migration 026: which workspaces are the public demo
--
-- The demo is an anonymous sign-in, and what it may ask of the free models is
-- limited (clockwork/demo_limit.py). A job runs with no token to say so, so
-- the workspace says it: set from the token on each visit, because adding an
-- email turns a demo workspace into an ordinary one.

alter table account add column if not exists anonymous boolean not null default false;

-- Demo workspaces that already exist. Supabase's auth.users says which; the
-- local stand-in for it has no such column.
do $$
begin
  if exists (
    select 1 from information_schema.columns
    where table_schema = 'auth' and table_name = 'users' and column_name = 'is_anonymous'
  ) then
    update account a set anonymous = true from auth.users u where u.id = a.id and u.is_anonymous;
  end if;
end $$;
