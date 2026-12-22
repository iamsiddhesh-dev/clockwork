-- Clockwork — migration 019: what is left of each model's free allowance
--
-- Every instance of the api and worker spends the same free allowance, so
-- what is left of it is kept here and not in a process. A call reserves its
-- share before it is sent and settles up afterwards
-- (docs/adr/0011-llm-gateway.md, clockwork/llm/capacity.py).
--
-- `llm_budget` is one allowance: whether it is paused, and its circuit
-- breaker. Its row is locked for as long as either function below runs, so
-- everything about one allowance happens one caller at a time. Neither ever
-- locks two, so they cannot deadlock.
--
-- `llm_bucket` is one limit on it, e.g. requests a day: how much is left as
-- of `refilled_at`. A bucket refills continuously, which is how groq counts,
-- or once a day at midnight somewhere, which is how the others count days.
--
-- No workspace owns these rows and none may see them: the api reads them as
-- the table owner, and clockwork_user is granted nothing.

create table llm_budget (
    budget        text primary key,
    -- The provider said to wait.
    blocked_until timestamptz,
    -- Outages in a row. Enough of them open the breaker until `open_until`;
    -- after that one caller at a time may try, and an answer closes it.
    failures      integer not null default 0,
    open_until    timestamptz
);

create table llm_bucket (
    budget      text not null references llm_budget(budget) on delete cascade,
    metric      text not null check (metric in
                  ('requests_minute', 'tokens_minute', 'requests_day', 'tokens_day')),
    capacity    double precision not null check (capacity >= 0),
    -- Below zero when a call used more than it reserved: a debt to refill.
    remaining   double precision not null,
    refilled_at timestamptz not null,
    -- When the provider itself last stated the capacity. Null: it is ours.
    learned_at  timestamptz,
    primary key (budget, metric)
);

-- ── bring an allowance up to date ───────────────────────────────────────
-- The caller holds the lock on its llm_budget row. `p_limits` is
-- {"requests_minute": 10, "requests_day": null, ...}: null for a limit that
-- exists but is not published, which has no bucket until the provider states
-- it. A stated capacity wins over ours for a week, then has to be stated
-- again: a limit that was raised would otherwise never be noticed.
create function llm_refill(p_budget text, p_limits jsonb, p_day_zone text, p_at timestamptz)
returns void language sql volatile as $$
  delete from llm_bucket b
  where b.budget = p_budget and p_limits->>b.metric is null
    and (b.learned_at is null or b.learned_at < p_at - interval '7 days');

  update llm_bucket b
  set capacity = c.capacity,
      learned_at = case when b.learned_at >= p_at - interval '7 days' then b.learned_at end,
      remaining = least(c.capacity, case
        when b.metric like '%\_day' and p_day_zone is not null then
          case when (b.refilled_at at time zone p_day_zone)::date < (p_at at time zone p_day_zone)::date
               then c.capacity else b.remaining end
        else b.remaining + c.capacity * greatest(0, extract(epoch from p_at - b.refilled_at))
             / case when b.metric like '%\_day' then 86400 else 60 end
      end),
      refilled_at = greatest(b.refilled_at, p_at)
  from (
    select metric, case when learned_at >= p_at - interval '7 days' then capacity
                        else (p_limits->>metric)::double precision end as capacity
    from llm_bucket where budget = p_budget
  ) c
  where b.budget = p_budget and b.metric = c.metric and c.capacity is not null;

  insert into llm_bucket (budget, metric, capacity, remaining, refilled_at)
  select p_budget, key, value::double precision, value::double precision, p_at
  from jsonb_each_text(p_limits) where value is not null
  on conflict do nothing;
$$;

-- ── before a call ───────────────────────────────────────────────────────
-- Take one request and `p_tokens` from every bucket, or from none.
-- Not granted: `wait_seconds` until it could be, 'infinity' if it never
-- could, and why. `probe`: the breaker was open and this is the one call let
-- through to see; nobody else is until it settles or `p_probe_seconds` pass.
--
-- The time is read after the lock is held. now() is fixed when the
-- transaction starts, so a caller that had queued for the lock would work
-- from a time before the previous caller's. `p_at` is for tests.
create function llm_reserve(
    p_budget text, p_limits jsonb, p_day_zone text, p_tokens integer, p_probe_seconds integer,
    p_at timestamptz default null,
    out granted boolean, out wait_seconds double precision, out reason text, out probe boolean
) language plpgsql volatile as $$
declare
  state llm_budget;
  bucket record;
  t timestamptz;
  short double precision;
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
    continue when bucket.remaining >= bucket.need;
    if bucket.metric like '%\_day' and p_day_zone is not null then
      short := extract(epoch from
        (((t at time zone p_day_zone)::date + 1)::timestamp at time zone p_day_zone) - t);
    else
      short := (bucket.need - bucket.remaining) / bucket.capacity
               * case when bucket.metric like '%\_day' then 86400 else 60 end;
    end if;
    if short > wait_seconds then
      wait_seconds := short;
      reason := bucket.metric || ' spent';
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

-- ── after a call ────────────────────────────────────────────────────────
-- `p_requests` and `p_tokens` are what to give back, tokens negative if the
-- call used more than it reserved. `p_observed` is what the provider said:
-- {"requests_day": {"capacity": 100, "remaining": 73}}. It only ever lowers
-- what we think is left, because the provider has not yet seen calls that
-- are reserved here and still on their way. The exception is a capacity that
-- changed: then our count was of something else.
--
-- `p_failed`: the provider is in trouble, as opposed to refusing or
-- answering. `p_trip` failures in a row open the breaker, for
-- `p_open_seconds`, doubling each time a probe fails, up to ten minutes.
create function llm_settle(
    p_budget text, p_limits jsonb, p_day_zone text, p_requests integer, p_tokens integer,
    p_observed jsonb, p_block_seconds double precision,
    p_failed boolean, p_probe boolean, p_trip integer, p_open_seconds integer,
    p_at timestamptz default null
) returns void language plpgsql volatile as $$
declare
  state llm_budget;
  t timestamptz;
begin
  select * into state from llm_budget where budget = p_budget for update;
  if not found then
    return;
  end if;
  t := coalesce(p_at, clock_timestamp());
  perform llm_refill(p_budget, p_limits, p_day_zone, t);

  update llm_bucket b
  set remaining = least(b.capacity,
        b.remaining + case when b.metric like 'tokens%' then p_tokens else p_requests end)
  where b.budget = p_budget;

  insert into llm_bucket as b (budget, metric, capacity, remaining, refilled_at, learned_at)
  select p_budget, o.key, (o.value->>'capacity')::double precision,
         (o.value->>'remaining')::double precision, t, t
  from jsonb_each(p_observed) o
  on conflict (budget, metric) do update
  set remaining = case when b.capacity = excluded.capacity
                       then least(b.remaining, excluded.remaining) else excluded.remaining end,
      capacity = excluded.capacity,
      learned_at = excluded.learned_at;

  if p_block_seconds > 0 then
    state.blocked_until := greatest(state.blocked_until, t + make_interval(secs => p_block_seconds));
  end if;
  if not p_failed then
    -- It answered, even if only to refuse: it is up.
    state.failures := 0;
    state.open_until := null;
  elsif p_probe or state.open_until is null then
    state.failures := state.failures + 1;
    if p_probe or state.failures >= p_trip then
      state.open_until := t + make_interval(secs => least(
        600, p_open_seconds * power(2, least(greatest(state.failures - p_trip, 0), 10))));
    end if;
  end if;
  -- Otherwise: one of several that were already out when the breaker opened.
  -- They are the same outage, and must not each double the wait.
  update llm_budget
  set blocked_until = state.blocked_until, failures = state.failures, open_until = state.open_until
  where budget = p_budget;
end $$;

alter table llm_budget enable row level security;
alter table llm_bucket enable row level security;

-- As in db/017: a public function is callable through supabase's data api
-- unless this is revoked.
revoke execute on function llm_refill(text, jsonb, text, timestamptz) from public, anon, authenticated;
revoke execute on function llm_reserve(text, jsonb, text, integer, integer, timestamptz)
  from public, anon, authenticated;
revoke execute on function llm_settle(
  text, jsonb, text, integer, integer, jsonb, double precision, boolean, boolean, integer, integer,
  timestamptz) from public, anon, authenticated;
