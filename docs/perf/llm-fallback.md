# model demand: before and after batching

date: 2026-12-20. the same five public job posts and a made-up profile, scored by `openai/gpt-oss-20b` on groq's free tier with the database faked. before is one call per posting, after is one call for five.

| run | requests | input tokens | output tokens | time |
|---|---|---|---|---|
| before, run 1 | 6 | 5,983 | 1,585 | 24s |
| before, run 2 | 7 | 6,461 | 1,517 | 27s |
| after, run 1 | 1 | 2,104 | 1,042 | 1s |
| after, run 2 | 1 | 2,104 | 1,401 | 2s |

time includes the pause between calls (5s), which is most of the "before" figure.

## scores for those runs

| run | scores, same posting order |
|---|---|
| before 1 | 20, 35, 30, 30, 20 |
| before 2 | 20, 55, 30, 70, 20 |
| after 1 | 35, 45, 30, 40, 35 |
| after 2 | 55, 60, 50, 55, 45 |

both vary a lot between identical runs. batched scores sit closer together within a run, so they may separate good from bad less well. five posts and two runs cannot settle that; it needs an eval set.

## pre-filter
on one fetch of the three feeds: 79 postings, 50 mentioned none of the profile's skills or project tags, 0 had a stated budget under the floor. links were not checked for this run.

## capacity, from these numbers
scoring 10 postings was about 12 to 14 requests and is now 2. against 100 requests a day per groq model, that is the difference between 7 and 50 such runs. retries are not counted.

## each model on its own
2026-12-21. the same five posts scored in one call, then a two-step tool run. every call returned a valid result except where noted.

| model | score batch | output tokens | tool run |
|---|---|---|---|
| groq gpt-oss-120b | 19s | 501 | 1s |
| groq gpt-oss-20b | 1s | 395 | 1s |
| gemini 3.5 flash-lite | 3s | 412 | 7s |
| gemini 3.1 flash-lite | 2s | 457 | 2s |
| openrouter glm-5.3 free | 70s | 5,102 | 3s |
| gemini 3.8 flash (dropped) | 58s, 57s | 1,749, 2,633 | 139s, then 503 |

## the whole flow with groq forced to 429
local api against supabase: kickoff, pitch, client reply, quote, invoice, then 30 days forward. 11 runs completed, none failed, 40s for kickoff.

| role | model that answered | requests | input | output |
|---|---|---|---|---|
| extractor | gemini 3.5 flash-lite | 2 | 2,680 | 599 |
| extractor | gemini 3.1 flash-lite | 1 | 1,187 | 138 |
| orchestrator | gemini 3.5 flash-lite | 7 | 20,598 | 406 |
| writer | gemini 3.5 flash-lite | 5 | 3,858 | 680 |

the 3.1 row is an unforced fallback: 3.5 returned 503 once.

## not measured
- answer quality across providers. scores differ by model and there is no eval set yet.
- latency on vercel.
