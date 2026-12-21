-- Clockwork — migration 016: a task's key is unique within its workspace
--
-- `task.idempotency_key` ("follow_up:thread:<id>") was unique across every
-- workspace. Arming a task whose key another workspace already held reached
-- that workspace's row: the upsert's `where task.user_id = excluded.user_id`
-- kept it from changing hands, but under row level security postgres refuses
-- the statement instead, and refusing it says the other row exists. Keys
-- that are unique per workspace never meet another workspace's at all.

alter table task drop constraint if exists task_idempotency_key_key;
alter table task add constraint task_user_key_unique unique (user_id, idempotency_key);
