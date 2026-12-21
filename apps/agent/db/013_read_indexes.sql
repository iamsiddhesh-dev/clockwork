-- Indexes for the queries the api sends, chosen from EXPLAIN ANALYZE
-- (scripts/explain_reads.py, docs/perf/reads.md). Most are a workspace's rows in
-- the order a screen lists them. Where one starts with user_id it replaces the
-- older index on user_id alone.

-- newest first
create index if not exists idx_agent_run_recent    on agent_run (user_id, started_at desc);
create index if not exists idx_agent_event_recent  on agent_event (user_id, created_at desc);
create index if not exists idx_thread_recent       on thread (user_id, last_message_at desc nulls last);
create index if not exists idx_deal_recent         on deal (user_id, updated_at desc);
create index if not exists idx_approval_decided
    on approval (user_id, decided_at desc nulls last);

-- today's and this fortnight's spend, answered from the index
create index if not exists idx_token_ledger_spend
    on token_ledger (user_id, created_at) include (cost_usd);

-- the scheduler looks across workspaces for what is pending and due
create index if not exists idx_task_due            on task (due_at) where status = 'pending';

-- foreign keys that deleting a row has to check
create index if not exists idx_opportunity_deal    on opportunity (deal_id);
create index if not exists idx_approval_run        on approval (run_id);

drop index if exists idx_agent_run_user;
drop index if exists idx_agent_event_user;
drop index if exists idx_thread_user;
drop index if exists idx_deal_user;
drop index if exists idx_token_ledger_user;
