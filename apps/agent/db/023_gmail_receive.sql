-- Clockwork — migration 023: reading a client's answer from Gmail
--
-- Each connected mailbox is checked every few minutes by a `check_mail` job.
-- `history_id` is how far it has read (Gmail's own cursor). A message taken
-- from Gmail keeps its Gmail id, one row per id, so a check can be repeated.
--
-- A run set off by a client's words is limited to that conversation
-- (`agent_run.limited_to_thread`), and one that has read a client's email
-- (`read_email`) may only use models that do not train on what they are sent.
-- See docs/adr/0015-gmail-receive.md.

alter table mailbox
    add column history_id      text,
    add column check_queued_at timestamptz,
    add column checked_at      timestamptz;

alter table message
    add column gmail_message_id text,
    add column sender           text;    -- the address a received email came from

create unique index message_gmail_once on message (user_id, gmail_message_id)
    where gmail_message_id is not null;

alter table agent_run
    add column limited_to_thread uuid,
    add column read_email        boolean not null default false;

-- What a received email is matched against: the letters sent on its Gmail thread.
create index outbox_gmail_thread on outbox (user_id, gmail_thread_id)
    where gmail_thread_id is not null;

-- ── when a mailbox is due a check ───────────────────────────────────────
-- Not while one is queued or running, and not for an hour after one gave up:
-- a mailbox that cannot be read must not add a dead job every few minutes.
create function mail_check_due(m mailbox) returns boolean language sql stable as $$
  select m.status = 'connected'
     and (m.check_queued_at is null or m.check_queued_at <= now() - interval '5 minutes')
     and not exists (
       select 1 from job j
       where j.user_id = m.user_id and j.kind = 'check_mail'
         and (j.status in ('queued', 'leased')
              or j.status = 'dead' and j.finished_at > now() - interval '1 hour')
     )
$$;

-- Queue the checks that are due. The row lock and `skip locked` let callers
-- that arrive together queue each one once.
create function promote_mail_checks() returns integer language sql volatile as $$
  with due as materialized (
    select m.user_id from mailbox m where mail_check_due(m) for update of m skip locked
  ), marked as (
    update mailbox m set check_queued_at = now() from due
    where m.user_id = due.user_id returning m.user_id
  ), queued as (
    insert into job (user_id, kind) select user_id, 'check_mail' from marked returning 1
  )
  select count(*)::integer from queued
$$;

-- A mailbox due a check is work waiting, so the schedule that already asks
-- this (infra/supabase/worker-cron.sql) wakes the api for it unchanged.
create or replace function job_work_waiting() returns boolean language sql stable as $$
  select exists (select 1 from job where status = 'queued' and run_after <= now())
      or exists (select 1 from job where status = 'leased' and lease_until < now())
      or exists (select 1 from mailbox m where mail_check_due(m))
$$;

revoke execute on function mail_check_due(mailbox) from public, anon, authenticated;
revoke execute on function promote_mail_checks() from public, anon, authenticated;
