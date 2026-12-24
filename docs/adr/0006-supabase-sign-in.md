# adr-0006: sign in with supabase auth, verify tokens in the api

status: accepted · date: 2026-12-21

## context
a workspace was identified by its id, sent as `X-Clockwork-Account`, and anyone holding the id or the onboarding email could open it. no password, no expiry, no revocation. the supabase project already runs supabase auth and signs its tokens with an es256 key, published as a jwks. no workspaces exist on supabase yet (0 accounts, 0 auth users on 2026-12-21), so nothing old has to be carried across.

the first thirty seconds still matter: a visitor must see a working product without waiting for an email.

## decision
- the web app signs people in with supabase auth: a magic link, or anonymous sign-in for the demo. every supabase auth call runs on the server (server actions, route handlers, `proxy.ts`), and the session cookies are `httpOnly`.
- the browser gets only the short-lived access token, from a same-origin `/auth/token` route, and sends it as `Authorization: Bearer`. the api checks the signature against the project's jwks (cached in the process), plus `aud`, `iss` and `exp`. the token's `sub` is the workspace id: `account.id = auth.users.id`.
- the account row is created on the first request a valid token makes. deleting a workspace deletes the `auth.users` row in the same transaction.
- the run trace reads its stream with `fetch` and the same header, so no credential goes in a url.
- "try the demo" signs in anonymously, then `POST /demo` seeds that workspace once. only anonymous users with no profile can be seeded.

## rejected alternatives
- ask supabase who the token belongs to on every request (`/auth/v1/user`): a network round trip on every api call, and the api fails when supabase auth is slow.
- verify with the legacy shared jwt secret: the project signs with es256, and a shared secret in the api could also mint tokens.
- supabase's default cookies, readable by page scripts: a script injected into the page could read the refresh token and keep the account for as long as it likes. with `httpOnly` it gets at most an hour.
- send every api call through the web server (a backend-for-frontend), so no token reaches the browser: a second serverless hop on every call, for a gain over a one-hour token that is small.
- a short-lived signed token in the stream url (the original plan): a new secret to configure, an extra round trip before each stream, and still a credential in urls and logs.
- a foreign key from `account.id` to `auth.users.id`: the local stack has no auth server, so tokens from the cloud project name users the local database does not have. the delete route removes both rows instead.
- let a magic-link sign-in claim an old workspace by its email: there are none to claim.

## consequences
- local development signs in against the cloud project's auth and keeps data in the local postgres. tests sign their own tokens with a key made in the test process.
- the api needs `SUPABASE_URL` again. the web app needs `SUPABASE_URL` and `SUPABASE_ANON_KEY`, read on its server only.
- magic links need an smtp sender: supabase's built-in one only delivers to the project's team, two emails an hour.
- the email templates are changed to send `token_hash` links to `/auth/callback`, so a link opened in another browser still works. the dashboard steps are in docs/DEVELOPMENT.md.
- anonymous users never expire on their own. they need a cleanup job, and captcha on sign-in before the demo is promoted. ([0028](0028-idle-demos.md) added the cleanup.)
- a deleted workspace's access token is still valid for up to an hour, but names no account, so every call gets 401.
- row-level security can now use `auth.uid()`, because the workspace id is the auth user id.
