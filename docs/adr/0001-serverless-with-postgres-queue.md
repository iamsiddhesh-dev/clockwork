# adr-0001: serverless hosting with a postgres job queue

status: accepted · date: 2026-12-12

## context
clockwork needs work that runs later: follow-ups after days, payment chases, retries. the project must run on free tiers with no card, so any host that asks for one is out. the hackathon build hosts the api on vercel, where no process lives between requests, and wakes it every 5 minutes from a github actions cron, which github may start late.

## decision
keep the api serverless on vercel. keep jobs in a durable queue table in supabase postgres. pg_cron and pg_net call the worker endpoint every minute. jobs are claimed atomically with `for update skip locked`, so overlapping triggers never double-run a job. the queue itself is not built yet.

## rejected alternatives
- oracle, fly or gcp always-free vm: all ask for a card at signup, which breaks the no-card rule.
- redis or an external queue service: another account and another free tier to track, and a second place where a job can be lost. postgres already holds the data and gives transactional enqueue.
- github actions cron as the scheduler: late and unreliable starts, five minute floor, and it ties job timing to a repository setting.

## consequences
- one datastore to run, back up and reason about.
- timing granularity is one minute, which is enough for follow-ups measured in days.
- serverless time limits cap how long one worker invocation may run; long jobs must be split into steps.
- the vercel and supabase free terms must be rechecked before the queue relies on pg_cron and pg_net.
