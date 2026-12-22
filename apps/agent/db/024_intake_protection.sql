-- Clockwork — migration 024: intake form messages judged to be spam
--
-- The message is kept, so a wrong call loses nothing. No deal is made and no
-- agent run answers it until a person says it is not spam
-- (docs/adr/0016-intake-protection.md).
--
-- The form's rate limits need no table: they are rows of llm_budget and
-- llm_bucket (db/019), named 'intake/...'.

alter table thread add column spam_reason text;   -- null: not judged spam
