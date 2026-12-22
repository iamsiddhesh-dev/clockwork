# finding a limit without hitting it

## problem
the app runs on free model tiers, and moved to the next provider when one said no. but it only learned by being told. each server instance kept its own memory of who was limited, so each had to be refused once. an outage was worse: nothing remembered it, so every call tried the broken provider first and waited for it to fail. and the first model call in a process spent 13 seconds importing a library.

## measurement
two fake providers and six processes making 30 calls. a provider allowing 10 a minute refused 6. one that was down was tried 30 times, and the calls took 40 seconds in total instead of 6.

then the real providers, one small request each, reading the headers.
- groq had used 27 of 100 requests and said the day resets in 6h28m48s. that is exactly 27 times 864 seconds: its "day" is a bucket that gives back one request every 14 minutes.
- gemini sends no numbers at all until it refuses. then it names the quota and its size.
- groq answers a request that is too big with "rate_limit_exceeded" and a retry-after of 44 seconds. it would never have fitted.

## options
- the counters: redis, or the postgres already there.
- the arithmetic: python holding a lock across four round trips, or one function in the database.
- the provider's own count: trust it, or treat it as a hint.

## decision
reserve before calling, settle after, in postgres, one row locked per model. the provider's number may lower our count but not raise it, because it has not seen the calls still on their way. a breaker, shared the same way, lets one caller at a time test a provider that was down. (docs/adr/0011-llm-gateway.md)

## result
- refusals from the limited provider: 6 to 0, with the same 10 answers from it.
- tries on the broken one: 30 to 6, and 40 seconds to 14.
- first model call in a process: 13 seconds to half a second.
- in a real run groq's minute ran short after three requests, and the run finished on gemini without anyone being refused.
- 21 guards were broken on purpose. one survived, a stop reason that strands corrects by itself, and it now has its own test.
- the test for "never hand out the same request twice" also deserved suspicion. with the lock removed it still passed, because another update inside happened to lock the same rows. with that gone too, it handed out 24 of 20 and failed.
- a guess about gemini's wording for a bad key was wrong, and so was the test, which used the same guess. one real request with a made-up key settled it.

## lesson
providers tell you more than their documentation does, but only if you ask them: the reset time, the misleading error code and the bad key's wording all came from one cheap request each. a fake built from a guess only proves the guess agrees with itself.
