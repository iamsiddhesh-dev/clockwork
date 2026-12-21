-- Clockwork — migration 017: a job queue in postgres
--
-- `task` says what should happen and when ("follow up thread X on day D").
-- `job` is one execution of something: who has it, how many tries it has
-- had, when it may run again, why it last failed. A due task is promoted into
-- a job; the routes that do slow work will enqueue jobs directly.
--
-- A worker takes a job with a lease: `status = 'leased'` until
-- `lease_until`, renewed while the job runs. A worker that dies stops
-- renewing, the lease runs out, and the job goes back to `queued` with the
-- attempt counted. `attempts` doubles as the lease's fencing token: a worker
-- may close a job only while `attempts` is still the number it leased it
-- with, so one whose lease ran out and was taken over cannot overwrite the
-- new holder's result. See docs/adr/0008-job-queue.md.

create table job (
    id              uuid primary key default gen_random_uuid(),
    user_id         uuid not null references account(id) on delete cascade,
    kind            text not null,          -- names the code that runs it
    payload         jsonb not null default '{}',
    priority        smallint not null default 100,   -- lower runs first
    status          text not null default 'queued'
                    check (status in ('queued', 'leased', 'succeeded', 'dead')),
    run_after       timestamptz not null default now(),
    attempts        integer not null default 0,      -- leases taken so far
    max_attempts    integer not null default 5 check (max_attempts >= 1),
    leased_by       text,
    leased_at       timestamptz,                     -- start of the latest attempt
    lease_until     timestamptz,
    finished_at     timestamptz,
    last_error      text,
    idempotency_key text,
    created_at      timestamptz not null default now(),
    -- Per workspace: a key unique across workspaces would make one
    -- workspace's insert collide with, and so reveal, another's.
    constraint job_user_key_unique unique (user_id, idempotency_key),
    constraint job_lease_only_while_leased check ((status = 'leased') = (lease_until is not null))
);

-- What the lease query walks, in the order it takes jobs.
create index job_queued on job (priority, run_after) where status = 'queued';
-- What the reaper looks for.
create index job_leased on job (lease_until) where status = 'leased';
-- A workspace's own list (the dead letter screen).
create index job_user_status on job (user_id, status, created_at desc);
-- Each kind's latest durations, and the cleanup of old finished jobs.
create index job_succeeded_kind on job (kind, finished_at desc) where status = 'succeeded';
create index job_succeeded on job (finished_at) where status = 'succeeded';

-- A run started by a job, so a run whose worker died can be closed when its
-- lease is reaped instead of showing `running` forever.
alter table agent_run add column job_id uuid references job(id) on delete set null;
create index idx_agent_run_job on agent_run (job_id) where job_id is not null;

-- ── row level security, like every other table (db/015) ────────────────
alter table job enable row level security;
create policy job_own_rows on job for all to clockwork_user
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));
grant select, insert, update, delete on job to clockwork_user;

-- ── wake a listening worker ────────────────────────────────────────────
-- A worker running as a long-lived process LISTENs on `clockwork_job` and
-- drains at once instead of at its next poll. Only for jobs that can run
-- now: leases, renewals and backed-off retries change rows constantly and
-- would wake it for nothing. NOTIFY is delivered on commit, so it works
-- through the transaction pooler too; only LISTEN needs a session.
create function job_notify_runnable() returns trigger language plpgsql as $$
begin
  if exists (select 1 from changed where status = 'queued' and run_after <= now()) then
    perform pg_notify('clockwork_job', '');
  end if;
  return null;
end $$;

create trigger job_inserted after insert on job
  referencing new table as changed
  for each statement execute function job_notify_runnable();

create trigger job_updated after update on job
  referencing new table as changed
  for each statement execute function job_notify_runnable();

-- ── due tasks into jobs ─────────────────────────────────────────────────
-- Due by the workspace's own clock: real time plus its demo offset, the sum
-- clock.now() makes. A task moves to `running` and gets a job in the same
-- statement, so it is promoted once however many callers race: the row
-- lock serialises them and `skip locked` lets the others pass. `due` is
-- materialized so that it runs once: inlined into the update, postgres may
-- run it again per row, and a locking `limit` then returns more rows than
-- it says (repo/jobs.py's lease has the same note).
--
-- Called by the worker before it drains (for every workspace, as the table
-- owner; for one, as that workspace, under row level security) and by
-- pg_cron on the hosted database, which then wakes the api only when there
-- is work (infra/supabase/worker-cron.sql).
--
-- The job's kind names the code path, which is what decides how long it
-- takes: a payment check is one model call, anything else an agent run.
-- The key counts firings, so a task re-armed to an earlier date still gets
-- a job of its own.
create function promote_due_tasks(p_user uuid default null, p_limit integer default 100)
returns integer language sql volatile as $$
  with due as materialized (
    select t.id from task t
    left join app_setting s on s.user_id = t.user_id
    where t.status = 'pending'
      and t.due_at <= now() + make_interval(secs => coalesce(s.clock_offset_seconds, 0))
      and (p_user is null or t.user_id = p_user)
    order by t.due_at, t.id
    limit p_limit
    for update of t skip locked
  ), fired as (
    update task t set status = 'running', attempts = t.attempts + 1
    from due where t.id = due.id
    returning t.id, t.user_id, t.kind, t.due_at, t.attempts
  ), queued as (
    insert into job (user_id, kind, payload, idempotency_key)
    select user_id,
           case when kind = 'invoice_chase' then 'payment_check' else 'scheduled_run' end,
           jsonb_build_object('task_id', id, 'due_at', due_at),
           'task:' || id || ':' || attempts
    from fired
    on conflict (user_id, idempotency_key) do nothing
    returning 1
  )
  select count(*)::integer from queued
$$;

-- Whether a drain would find anything: a runnable job or a lease to reap.
-- pg_cron asks this before it calls the api, so an idle minute costs one
-- query in postgres instead of a serverless invocation.
create function job_work_waiting() returns boolean language sql stable as $$
  select exists (select 1 from job where status = 'queued' and run_after <= now())
      or exists (select 1 from job where status = 'leased' and lease_until < now())
$$;

-- Functions are callable by everyone unless revoked, and supabase's data
-- api offers public functions as /rpc. Only the api's own role calls these.
revoke execute on function promote_due_tasks(uuid, integer) from public, anon, authenticated;
revoke execute on function job_work_waiting() from public, anon, authenticated;
grant execute on function promote_due_tasks(uuid, integer) to clockwork_user;
