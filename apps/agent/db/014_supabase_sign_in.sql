-- Clockwork — migration 014: sign in with supabase auth
--
-- A workspace is now opened by a verified supabase access token, and its id
-- is the auth user's id (docs/adr/0006-supabase-sign-in.md). The email that
-- used to open a workspace with no check at all is no longer a way in, so
-- the copy of it on `account` and its unique index go. The address someone
-- signs in with lives in auth.users; the one clients see stays on profile.
--
-- Workspaces made before this have ids that no auth user has, so no token
-- can open them. There were none on the hosted project when this ran.

drop index if exists account_email_unique;
alter table account drop column if exists email;
