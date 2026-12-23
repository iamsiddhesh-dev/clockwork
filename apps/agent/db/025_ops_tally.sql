-- Clockwork — migration 025: counts the ops page cannot work out later
--
-- Jobs and approvals keep their own history. What happens to a model call, and
-- a lease running out, leave nothing to count: the next attempt writes over
-- it. So they are counted as they happen, a row per hour, name and label
-- (docs/adr/0017-logs-errors-and-the-ops-page.md).
--
--   llm.served, llm.limited, llm.down, ...   label: the model's allowance
--   llm.skipped  not sent: our own count said there was no room
--   job.lease_expired                         label: the job's kind
--
-- No workspace owns these rows and none may see them: the api writes and reads
-- them as the table owner, and clockwork_user is granted nothing.

create table ops_tally (
    hour  timestamptz not null,
    name  text not null,
    label text not null,
    n     bigint not null default 0,
    primary key (hour, name, label)
);

alter table ops_tally enable row level security;
