# decisions

each page says what forced the decision, what was chosen, what was rejected and why, and what it costs. a page keeps the date it was written; where a later one changed it, it says so. there is no 0002: it was replaced by 0011.

## start with these
- [0012](0012-agent-loop.md): our own agent loop, resumed from a saved transcript
- [0014](0014-gmail-send.md): sending approved letters from the freelancer's gmail, once
- [0008](0008-job-queue.md): a job queue in postgres, with leases

## the agent and the models
- [0011](0011-llm-gateway.md): one gateway for model calls, with the free allowance counted in postgres
- [0013](0013-when-capacity-runs-low.md): what gives way when the free allowance runs low
- [0018](0018-load-tests-and-evals.md): load against a fake model, evals against the real ones
- [0019](0019-demo-limit.md): a limit on what the public demo asks of the models

## work that has to happen once
- [0001](0001-serverless-with-postgres-queue.md): serverless hosting with a postgres job queue
- [0009](0009-idempotent-writes.md): writes that are safe to repeat, and an outbox
- [0010](0010-async-routes.md): slow work answers 202, a job does it, the screen follows the run
- [0021](0021-hold-before-sending.md): a yes is held ten seconds before anything happens
- [0022](0022-undo-paid.md): "mark as paid" keeps what it changed, so it can be taken back
- [0027](0027-outdated-reply-drafts.md): a client's new message puts the waiting reply aside

## data
- [0003](0003-direct-postgres.md): a direct postgres pool for writes that belong together
- [0004](0004-check-idle-connections.md): test a pooled connection only after it has sat idle
- [0005](0005-void-rejected-drafts.md): rejecting a quote or invoice card voids its draft
- [0020](0020-live-updates.md): the database says when a screen is out of date

## who gets in, and what a stranger can reach
- [0006](0006-supabase-sign-in.md): sign in with supabase auth, verify tokens in the api
- [0028](0028-idle-demos.md): a demo nobody opens for 30 days is deleted
- [0007](0007-row-level-security.md): row level security on the api's own queries
- [0015](0015-gmail-receive.md): reading a client's answer from gmail
- [0016](0016-intake-protection.md): what stands between the public form and the agent
- [0025](0025-pages-others-name.md): pages named by others are read on the public internet only
- [0026](0026-public-api-docs.md): the api's own documentation stays public

## running it, and the pages
- [0017](0017-logs-errors-and-the-ops-page.md): logs with ids, errors without words, an ops page from sql
- [0023](0023-settings-save-themselves.md): settings save one field at a time, in order, with undo
- [0024](0024-front-page.md): the front page is its own static page, shown at / by the proxy
