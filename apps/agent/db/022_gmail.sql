-- Clockwork — migration 022: sending from the freelancer's own Gmail
--
-- `mailbox` is the Gmail account a workspace connected. Its refresh token is
-- encrypted by the api before it gets here (mailbox.py), so a copy of this
-- table sends nothing. `suppression` is who asked not to get email.
--
-- The outbox gains what a letter needs to go out once. How it goes, to whom
-- and under what subject are fixed when a person approves it. `draft_id` is
-- the Gmail draft it was saved as: sending a draft removes it, so a second
-- attempt can tell whether the first one sent.
-- See docs/adr/0014-gmail-send.md.

create table mailbox (
    user_id       uuid primary key references account(id) on delete cascade,
    email         text not null,
    refresh_token text not null,           -- encrypted
    -- `lapsed`: google no longer accepts the token. Reconnecting fixes it.
    status        text not null default 'connected' check (status in ('connected', 'lapsed')),
    daily_cap     integer not null default 20 check (daily_cap between 1 and 400),
    connected_at  timestamptz not null default now()
);

create table suppression (
    id         uuid primary key default gen_random_uuid(),
    user_id    uuid not null references account(id) on delete cascade,
    email      text not null check (email = lower(email)),
    reason     text not null check (reason in ('opt_out', 'manual')),
    created_at timestamptz not null default now(),
    unique (user_id, email)
);

alter table outbox
    add column transport        text not null default 'stub' check (transport in ('stub', 'gmail')),
    add column to_email         text,
    add column subject          text,
    -- When an attempt to send began. Counts towards the day's cap from then.
    add column sending_at       timestamptz,
    add column sent_from        text,
    add column draft_id         text,
    add column gmail_message_id text,
    add column gmail_thread_id  text,
    add constraint outbox_gmail_is_addressed
        check (transport = 'stub' or (to_email is not null and subject is not null));

-- What counting a workspace's day walks.
create index outbox_gmail_day on outbox (user_id, sending_at) where transport = 'gmail';

alter table mailbox enable row level security;
create policy mailbox_own_rows on mailbox for all to clockwork_user
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));
grant select, insert, update, delete on mailbox to clockwork_user;

alter table suppression enable row level security;
create policy suppression_own_rows on suppression for all to clockwork_user
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));
grant select, insert, update, delete on suppression to clockwork_user;
