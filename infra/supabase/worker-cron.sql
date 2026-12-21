-- The hosted worker's schedule: pg_cron wakes the api, which has no process
-- of its own on Vercel (apps/agent/src/clockwork/worker.py).
--
-- Not a migration: plain postgres (compose, ci) has no pg_cron or pg_net.
-- Run it in the Supabase SQL editor, in this order:
--
--   1. apply apps/agent/db/017_jobs.sql (scripts/migrate.py)
--   2. deploy the api that has POST /internal/worker/drain
--   3. this file, after putting the two Vault secrets in (step 2 below)
--
-- Not before the deploy: the cron job promotes due tasks into jobs, which an
-- older api would never run.
--
-- Every minute, inside postgres: turn due tasks into jobs, then call the api
-- only if a job is runnable or a lease ran out (job_work_waiting, db/017).
-- An idle minute is two cheap queries here instead of a serverless
-- invocation; Vercel's free plan has 1M invocations and 4 active CPU hours a
-- month, and a call a minute is 43,200 of them.
--
-- The secret travels in an Authorization header, so pg_net keeps it in
-- net.http_request_queue until the request is sent. Only the table owner
-- can read that table, and the owner can read Vault anyway.

-- ── 1. extensions ───────────────────────────────────────────────────────
create extension if not exists pg_cron with schema pg_catalog;
create extension if not exists pg_net with schema extensions;

-- ── 2. secrets, once, by hand (values are not kept in the repo) ─────────
--   select vault.create_secret('https://<api host>/internal/worker/drain', 'worker_drain_url');
--   select vault.create_secret('<the api project''s CRON_SECRET>', 'worker_drain_secret');
-- To change one later: vault.update_secret(id, new_value), with the id from
-- vault.secrets.

-- ── 3. the schedule ─────────────────────────────────────────────────────
-- Scheduling under a name that exists replaces that job, so this can be run
-- again after a change.
select cron.schedule(
  'worker-drain',
  '* * * * *',
  $job$
    select promote_due_tasks();
    select net.http_post(
      url := (select decrypted_secret from vault.decrypted_secrets where name = 'worker_drain_url'),
      headers := jsonb_build_object(
        'Authorization',
        'Bearer ' || (select decrypted_secret from vault.decrypted_secrets where name = 'worker_drain_secret')
      ),
      -- longer than the drain's own budget (240s), so pg_net does not give
      -- up on a call that is still working
      timeout_milliseconds := 300000
    )
    where job_work_waiting();
  $job$
);

-- pg_cron records every run. Keep a week.
select cron.schedule(
  'worker-drain-history',
  '13 3 * * *',
  $job$ delete from cron.job_run_details where end_time < now() - interval '7 days' $job$
);

-- ── checking it ─────────────────────────────────────────────────────────
--   select jobname, schedule, active from cron.job;
--   select status, return_message, start_time from cron.job_run_details
--     order by start_time desc limit 10;
--   select status_code, left(content, 200), created from net._http_response
--     order by created desc limit 10;
-- To stop it: select cron.unschedule('worker-drain');
