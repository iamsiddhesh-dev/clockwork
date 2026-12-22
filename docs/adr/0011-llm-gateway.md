# adr-0011: one gateway for model calls, with the free allowance counted in postgres

status: accepted · date: 2026-12-22

## context
adr-0002 gave each role a list of free providers and moved to the next one on a 429. what it knew about limits lived in one process, so every serverless instance found each limit by hitting it, and an outage was found again by every single call. with six processes making 30 calls between them, a limited provider refused 6 and a failing one was tried 30 times (`docs/perf/llm-gateway.md`). litellm, which carried the calls, took about 13 s to import before the first one.

## the providers, probed 2026-12-22

| provider | limits | what it says |
|---|---|---|
| groq, per model | 10/min, 100/day, 8k tokens/min, 200k tokens/day | headers on every reply: requests left today, tokens left this minute. refills continuously, one request every 864 s. a refused request is not counted |
| gemini flash-lite, per model | 15/min seen on 3.1. the daily limit is not published | nothing until it refuses, then the quota's name and size. days start at midnight pacific. a 503 counts |
| openrouter `:free`, all models together | 20/min, 50/day | a wait, sometimes because its own upstream is busy |

groq's numbers come from its reply headers and its limits page; the rest from refusals and the providers' docs.

## decision
- **every model call goes through `llm/`**, over plain http in the chat completions format all three providers accept. it does not know strands; one adapter does.
- **a call reserves its share before it is sent.** `llm_reserve` takes one request and an estimate of the tokens from every limit on that model, or from none, and otherwise says how long to wait. `llm_settle` gives back what was not used.
- **the count is in postgres, in two functions.** each locks one row, for one model's allowance, does all its work and commits: one round trip, and never two locks, so no deadlock.
- **a provider's own numbers only lower ours.** it has not yet seen calls that are reserved and still on their way. the exception is a limit that changed size: then its number replaces ours. that is how a cut limit applies on the next reply, and how an unpublished one is learned. a learned limit is forgotten after a week.
- **the breaker is per model and shared.** three outages in a row open it for 30 s, a timeout or a bad key at once. then one caller is let through; the wait doubles, up to ten minutes, each time that one fails.
- **no streaming.** nothing reads a reply as it is written, since the work runs in a job. without a stream there is no half-finished reply, so any failure can go to the next provider.

## rejected alternatives
- **redis (upstash) for the counters.** built for this, and faster. but it is a second service to run, secure and lose, to save a few milliseconds on calls that take seconds. if postgres is down there is no work to call a model for.
- **counting in python, under `select for update`.** easier to read, but four round trips instead of one, with every other caller waiting on the lock for all of them.
- **a breaker per provider**, which was the plan. gemini 3.1 answered 503 while 3.5 was fine, so one model's trouble would have shut the other.
- **trusting the provider's count as it is.** two calls at once would each undo the other's reservation.
- **refusing capability mismatches (tools, json mode) in the router.** all five models do both. size is the limit that matters, and the token bucket already turns away a request that could never fit.
- **openai's sdk as the client.** a large import for one post request.

## consequences
- two more round trips for each model call, about 10 ms together on a local database.
- estimates run high (about 1.1 to 1.5 times), so a nearly empty minute sends a call elsewhere slightly early.
- a bucket allows a burst and then refills, so where a provider counts a sliding minute it can still refuse now and then. that refusal pauses the model for everyone.
- a caller that dies mid-call leaves its reservation spent. it comes back as the bucket refills.
- the api runs these two functions as the table owner, because no workspace owns the numbers. the workspace role is granted nothing on them.
- strands and litellm stay installed until the agent loop is replaced. litellm is no longer imported.
- when nothing has room, work still waits or fails as before. putting off less urgent work is not built.
