-- Clockwork — migration 028: a yes that can be taken back, and what is unread
--
-- Approving a card used to do everything at once: the quote was marked sent
-- and the deal moved inside the request, before any letter had gone, so there
-- was nothing left to undo. Now a yes is held for a few seconds first
-- (`status = 'held'`). `held_job` is the one job that may carry it out: an
-- undo clears it, so a job left over from an earlier yes finds it is not the
-- one. See docs/adr/0021-hold-before-sending.md.
--
-- `thread.read_at` is how far the freelancer has read a conversation: when the
-- last message they were shown arrived here.

alter table approval
    add column held_until timestamptz,
    add column held_job   uuid,
    -- Why it could not be carried out, on a card that came back for it.
    add column last_error text;

alter table approval add constraint approval_held_has_a_job
    check ((status = 'held') = (held_job is not null and held_until is not null));

-- A held reminder is as live as a waiting one.
drop index approval_one_live_reminder;
create unique index approval_one_live_reminder on approval (user_id, (payload->>'invoice_id'))
where action_type = 'send_payment_chase' and status in ('pending', 'held', 'approved');

alter table thread add column read_at timestamptz;
-- Everything already here has had its chance to be read.
update thread set read_at = now();

-- When a message arrived here. `sent_at` can be Gmail's time, minutes before
-- we saw it, and now() is when its transaction began: read by either, a
-- message could arrive already behind `read_at`. Writers hold the thread's
-- row, so by the clock they come in the order they are committed.
alter table message alter column created_at set default clock_timestamp();
create index idx_message_arrived on message (thread_id, created_at desc);
drop index idx_message_thread;  -- the new one starts with the same column
