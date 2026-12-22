# adr-0002: an ordered list of free providers per model role

status: accepted; litellm and the per-process cooldowns are replaced by adr-0011 · date: 2026-12-20

## context
every model call went to groq's free tier. groq's rate limit page now lists 10 requests a minute, 100 a day, 8k tokens a minute and 200k a day for each gpt-oss model, per organisation. one onboarding plus one demo run was 22 agent invocations, several requests each, so two or three visitors could spend a day's allowance.

## free terms, checked 2026-12-20

| provider | used | limits | card | source |
|---|---|---|---|---|
| groq | yes | 10/min, 100/day, 8k tokens/min per model | no | rate limit docs; the table shown is labelled developer plan base limits |
| gemini (ai studio), flash-lite 3.5 and 3.1 | yes | not published; third parties report about 500/day, unverified | not stated; the key works with no billing set up | pricing page lists the models as free of charge |
| openrouter `:free` | yes | 20/min, 50/day, shared by all free models | no | limits docs |
| cerebras | no | $5 trial that expires after 30 days | verified payment method | rate limit docs |

## decision
- each role has an ordered list of models (`models.py`). a provider with no key is left out, so one key is still enough.
- `FallbackModel`, a strands model wrapping one litellm model per entry, sends each request to the first that accepts it. it works per request, so an agent run can change provider part way without repeating a tool.
- a 429 puts that model in a cooldown for its `Retry-After`; later requests skip it without calling. if every model is limited, the wait is reported, and nothing sleeps more than 30 seconds in a request.
- gemini flash is left out. measured here it took 57s to score a batch and 139s for a two-step tool run, then returned 503 overloaded; flash-lite did the same work in 2 to 7s. a slow fallback cannot fit a serverless time limit.
- the fit scorer starts on gemini flash-lite because it is called most and that model has the largest daily allowance. other roles start on groq.
- the ledger records provider, model and request count, one row per model that answered.

## rejected alternatives
- litellm `fallbacks=`: raises a bare `Exception` when all fail, so a rate limit cannot be told from a bug; ignores `Retry-After`; and strands drops the field naming the model that answered.
- litellm `Router`: has cooldowns, but strands calls `litellm.acompletion` directly, so it needs the same wrapper and adds a second configuration.
- cerebras: needs a payment method, which breaks the no-card rule.
- openrouter alone: 50 requests a day is less than groq.

## consequences
- cooldowns are per process. each serverless instance finds a limit by hitting it once. shared token buckets are not built.
- gemini's free tier uses submitted content to improve google's products. with a gemini key set, client messages and profile text can reach it. acceptable for a demo with no real client data, not beyond that.
- answers differ between providers. there is no eval set yet to say by how much.
- a provider with a bad key or a removed model is tried again on every request. it costs latency, not quota.
