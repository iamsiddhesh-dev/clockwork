-- Clockwork — migration 020: what an agent run has said and done, step by step
--
-- A run is a conversation with a model: the prompt, each reply, and what each
-- tool the model asked for gave back. Until now it lived in the memory of the
-- worker running it, so a run whose worker died started again from the
-- prompt, paid for every reply a second time, and could choose differently.
--
-- `agent_step` keeps it. Every message is saved before the next one is asked
-- for, and a tool that writes saves its result in the transaction that does
-- the writing. The next attempt reads the steps and goes on from the last.
--
-- `agent_event` stays what it was, the trace a person reads. This is the
-- transcript a model reads, in the format it is sent in, and never leaves the
-- api. See docs/adr/0012-agent-loop.md.

create table agent_step (
    run_id        uuid not null references agent_run(id) on delete cascade,
    -- 0 is the prompt. One message per number, so two workers on one run
    -- cannot both take the next step.
    step          integer not null check (step >= 0),
    user_id       uuid not null references account(id) on delete cascade,
    -- The steps are of no use once their job is done. They go when it does:
    -- two weeks after it succeeds, and never while it can still be retried.
    job_id        uuid references job(id) on delete cascade,
    message       jsonb not null,       -- as chat completions has it
    tokens        integer not null default 0,   -- in and out, for a model's reply
    created_at    timestamptz not null default now(),
    primary key (run_id, step)
);
-- The run a job already began, and the cascade above.
create index agent_step_job on agent_step (job_id) where job_id is not null;
create index agent_step_user on agent_step (user_id);

-- ── row level security, like every other table (db/015) ────────────────
alter table agent_step enable row level security;
create policy agent_step_own_rows on agent_step for all to clockwork_user
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));
grant select, insert, update, delete on agent_step to clockwork_user;
