-- which provider served each model call, and how many requests it took.
alter table token_ledger add column if not exists provider text;
alter table token_ledger add column if not exists requests integer;

-- every earlier row was served by groq.
update token_ledger set provider = 'groq' where provider is null and model_id like 'groq/%';
