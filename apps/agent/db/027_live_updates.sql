-- Clockwork — migration 027: tell an open page that something of its changed
--
-- The approval inbox asked for its list every 5 seconds and the app's frame
-- for its counts every 30, whether or not anything had happened. Now the
-- database says when: a message on the workspace's own private channel of
-- Supabase Realtime, naming the table and nothing else. The page then reads
-- what changed through the api, as before.
--
-- Not Realtime's "postgres changes": it needs a select policy for
-- `authenticated`, which would open those rows on the data api too, the thing
-- 015 closed (docs/adr/0020-live-updates.md).

create or replace function public.notify_workspace() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if tg_op = 'UPDATE' and new.status is not distinct from old.status then
    return null;
  end if;
  -- plain postgres has no realtime; the local stack stands one in
  if to_regprocedure('realtime.send(jsonb, text, text, boolean)') is not null then
    perform realtime.send(
      jsonb_build_object('table', tg_table_name), 'changed', 'user:' || new.user_id::text, true
    );
  end if;
  return null;
exception when others then
  -- a missed message costs a page a minute; it must never cost the write
  raise warning 'live update not sent: %', sqlerrm;
  return null;
end $$;

revoke execute on function public.notify_workspace() from public, anon, authenticated;

create trigger approval_changed after insert or update of status on approval
  for each row execute function public.notify_workspace();
create trigger agent_run_changed after insert or update of status on agent_run
  for each row execute function public.notify_workspace();

-- Who may join a private channel: a signed-in user, to their own and no other.
do $$
begin
  if to_regclass('realtime.messages') is not null then
    drop policy if exists clockwork_own_changes on realtime.messages;
    create policy clockwork_own_changes on realtime.messages
      for select to authenticated
      using (
        realtime.messages.extension = 'broadcast'
        and (select realtime.topic()) = 'user:' || (select auth.uid())::text
      );
  end if;
end $$;
