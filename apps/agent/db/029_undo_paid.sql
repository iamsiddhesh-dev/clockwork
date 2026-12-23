-- Clockwork — migration 029: "mark as paid" can be taken back
--
-- Marking an invoice paid moves the deal, stops the next payment check and
-- turns down the reminders waiting on it. What that was is kept here, in the
-- same transaction, so an undo puts back exactly that and nothing else. Null
-- for an invoice that is not paid, and for one marked before this.
-- See docs/adr/0022-undo-paid.md.

alter table invoice add column before_paid jsonb;
