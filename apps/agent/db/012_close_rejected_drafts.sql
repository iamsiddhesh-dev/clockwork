-- Rejecting a quote or invoice card used to leave its draft open, which stopped
-- the deal being quoted (or the quote invoiced) again. Close every draft that no
-- card can still send.

update quote q set status = 'void', updated_at = now()
where q.status = 'draft'
  and not exists (
      select 1 from approval a
      where a.user_id = q.user_id
        and a.action_type = 'send_quote'
        and a.status in ('pending', 'approved', 'executed')
        and a.payload->>'quote_id' = q.id::text
  );

update invoice i set status = 'void', updated_at = now()
where i.status = 'draft'
  and not exists (
      select 1 from approval a
      where a.user_id = i.user_id
        and a.action_type = 'send_invoice'
        and a.status in ('pending', 'approved', 'executed')
        and a.payload->>'invoice_id' = i.id::text
  );
