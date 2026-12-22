-- Clockwork — migration 021: who may spend the last of a day's allowance,
-- and answers already paid for
--
-- `llm_reserve` gains `p_keep`, the share of each *day's* allowance that the
-- caller must leave behind. Work nobody is waiting for passes more than zero,
-- so a scoring run cannot spend the requests a reply needs
-- (docs/adr/0013-when-capacity-runs-low.md). Minute limits are not held back:
-- they refill before anyone would give up.
--
-- The old signature is dropped, not overloaded. `p_keep` comes last and has a
-- default, so the calls an older deploy still makes resolve to this function.

drop function llm_reserve(text, jsonb, text, integer, integer, timestamptz);

create function llm_reserve(
    p_budget text, p_limits jsonb, p_day_zone text, p_tokens integer, p_probe_seconds integer,
    p_at timestamptz default null, p_keep double precision default 0,
    out granted boolean, out wait_seconds double precision, out reason text, out probe boolean
) language plpgsql volatile as $$
declare
  state llm_budget;
  bucket record;
  t timestamptz;
  short double precision;
  daily boolean;
  kept double precision;
begin
  granted := false; wait_seconds := 0; probe := false;
  insert into llm_budget (budget) values (p_budget) on conflict do nothing;
  select * into state from llm_budget where budget = p_budget for update;
  t := coalesce(p_at, clock_timestamp());
  perform llm_refill(p_budget, p_limits, p_day_zone, t);

  if state.open_until > t then
    wait_seconds := extract(epoch from state.open_until - t);
    reason := 'breaker open';
  end if;
  if state.blocked_until > t + make_interval(secs => wait_seconds) then
    wait_seconds := extract(epoch from state.blocked_until - t);
    reason := 'rate limited';
  end if;

  for bucket in
    select b.*, case when b.metric like 'tokens%' then p_tokens else 1 end as need
    from llm_bucket b where b.budget = p_budget order by b.metric
  loop
    if bucket.need > bucket.capacity then
      wait_seconds := 'infinity';
      reason := 'too large for ' || bucket.metric;
      return;
    end if;
    daily := bucket.metric like '%\_day';
    -- Never so much that the call could not fit a full bucket: holding back
    -- must delay a request, not rule it out.
    kept := case when daily
                 then least(p_keep * bucket.capacity, bucket.capacity - bucket.need) else 0 end;
    -- The slack is for 0.3 * 100 coming out a hair over 30.
    continue when bucket.remaining - kept >= bucket.need - 1e-6;
    if daily and p_day_zone is not null then
      short := extract(epoch from
        (((t at time zone p_day_zone)::date + 1)::timestamp at time zone p_day_zone) - t);
    else
      short := (bucket.need + kept - bucket.remaining) / bucket.capacity
               * case when daily then 86400 else 60 end;
    end if;
    if short > wait_seconds then
      wait_seconds := short;
      reason := bucket.metric
                || case when bucket.remaining >= bucket.need then ' kept back' else ' spent' end;
    end if;
  end loop;

  if wait_seconds > 0 then
    return;
  end if;

  update llm_bucket b
  set remaining = b.remaining - case when b.metric like 'tokens%' then p_tokens else 1 end
  where b.budget = p_budget;
  if state.open_until is not null then
    probe := true;
    update llm_budget set open_until = t + make_interval(secs => p_probe_seconds)
    where budget = p_budget;
  end if;
  granted := true;
end $$;

revoke execute on function llm_reserve(
  text, jsonb, text, integer, integer, timestamptz, double precision)
  from public, anon, authenticated;

-- ── answers already paid for ───────────────────────────────────────────
-- A model's structured answer to a question that only reads: the same prompt
-- and schema get the same answer without another request. `key` is a hash of
-- role, prompt and schema. Per workspace, like the prompts it is made from:
-- an answer shared across workspaces would tell one what another had asked.
create table llm_cache (
    user_id    uuid not null references account(id) on delete cascade,
    key        text not null,
    model_id   text not null,      -- who wrote it
    answer     jsonb not null,
    created_at timestamptz not null default now(),
    primary key (user_id, key)
);

-- What forgetting old answers walks.
create index llm_cache_created on llm_cache (created_at);

alter table llm_cache enable row level security;
create policy llm_cache_own_rows on llm_cache for all to clockwork_user
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));
grant select, insert, update, delete on llm_cache to clockwork_user;
