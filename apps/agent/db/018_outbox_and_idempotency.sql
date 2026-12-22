-- Clockwork — migration 018: an outbox, and writes that are safe to repeat
--
-- `outbox` is what a workspace has decided to send. Approving a card writes
-- the letter in the same transaction as everything else the approval does,
-- and queues a job that delivers it. If the transaction rolls back there is
-- no letter; if it commits the letter cannot be lost. The job is one attempt
-- to deliver and is forgotten after two weeks; the letter is the record.
--
-- `idempotency_key` remembers the answer to a write that carried an
-- Idempotency-Key header, in the transaction that did the write, so sending
-- the request again returns the first answer instead of doing it twice.
-- See docs/adr/0009-idempotent-writes.md.

create table outbox (
    id            uuid primary key default gen_random_uuid(),
    user_id       uuid not null references account(id) on delete cascade,
    -- One letter per approval, whatever the code above it does. Not null:
    -- nothing goes out that a person did not approve.
    approval_id   uuid not null unique references approval(id) on delete cascade,
    message_id    uuid references message(id) on delete set null,
    status        text not null default 'pending'
                  check (status in ('pending', 'sent', 'failed', 'withdrawn')),
    delivered_via text,
    last_error    text,
    created_at    timestamptz not null default now(),
    sent_at       timestamptz,
    constraint outbox_sent_has_a_time check ((status = 'sent') = (sent_at is not null))
);
create index outbox_user on outbox (user_id, created_at desc);

create table idempotency_key (
    user_id     uuid not null references account(id) on delete cascade,
    key         text not null check (length(key) between 1 and 200),
    -- What was asked, hashed: a key reused for something else is refused.
    request     text not null,
    -- Filled in before the transaction that claimed the key commits, so no
    -- other transaction ever sees them empty.
    status_code smallint,
    response    jsonb,
    created_at  timestamptz not null default now(),
    primary key (user_id, key)
);
create index idempotency_key_age on idempotency_key (created_at);

-- ── one live reminder per invoice ───────────────────────────────────────
-- "Chase now" racing a scheduled payment check could draft two: each looked
-- for a waiting reminder before the other had saved its own. Keep the newest
-- where that has already happened.
update approval a set status = 'rejected', decided_at = now()
where a.action_type = 'send_payment_chase' and a.status = 'pending'
  and exists (
    select 1 from approval b
    where b.user_id = a.user_id and b.action_type = a.action_type and b.status = 'pending'
      and b.payload->>'invoice_id' = a.payload->>'invoice_id'
      and (b.created_at, b.id) > (a.created_at, a.id)
  );
create unique index approval_one_live_reminder on approval (user_id, (payload->>'invoice_id'))
where action_type = 'send_payment_chase' and status in ('pending', 'approved');

-- ── row level security, like every other table (db/015) ────────────────
alter table outbox enable row level security;
create policy outbox_own_rows on outbox for all to clockwork_user
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));
grant select, insert, update, delete on outbox to clockwork_user;

alter table idempotency_key enable row level security;
create policy idempotency_key_own_rows on idempotency_key for all to clockwork_user
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));
grant select, insert, update, delete on idempotency_key to clockwork_user;
