# the agent loop: before and after

date: 2026-12-22. windows laptop, postgres in docker on the same machine. "before" is main at `34c42f7`.

## a run whose worker dies
`scripts/measure_resume.py`: a fake provider that always picks the same tools, and a client's reply worked through as a real job. it takes 7 model requests. the worker process is killed while it waits for reply 1, then again in a new run at reply 2, and so on; another worker finishes each run.

| killed at reply | 1 | 2 | 3 | 4 | 5 | 6 | 7 | extra in total |
|---|---|---|---|---|---|---|---|---|
| requests, before | 8 | 9 | 10 | 11 | 12 | 12 | 13 | 26 |
| requests, after | 8 | 8 | 8 | 8 | 8 | 8 | 8 | 7 |

- extra tokens over the seven runs: 45,685 before, 12,009 after. what is left is the one call each worker was killed in.
- before, the ledger never saw the agent's own replies from the attempt that died. after, it has 7 rows for every run.
- every run ended with one draft and two check-ins, before and after.
- without a crash nothing changes: 7 requests both ways, 12,077 tokens before and 12,009 after.

## a tool that runs out of model allowance once

| | before | after |
|---|---|---|
| the job | succeeded | queued again, then succeeded |
| the run says | "completed: i could not draft a reply." | completed |
| drafts waiting for approval | 0 | 1 |

## what the api carries

| | before | after |
|---|---|---|
| packages | 79 | 25 |
| installed, linux | 297 mb | 42 mb |
| docker image | 660 mb | 304 mb |
| modules loaded by importing the api | 1,424 | 720 |
| memory after import, peak | 98 mb | 73 mb |
| import, linux container, median of 8 | about 4.0 s | about 2.6 s |
| the same, range | 2.5 to 9.4 s | 1.6 to 7.2 s |
| import on windows, fresh processes | 7.0 to 11.1 s (5) | 1.9 to 4.0 s (6) |

import times were noisy and the ranges overlap. the direction held on both systems; the exact saving should not be trusted. the sizes and counts are exact.

## on real providers
- structured output, 8 requests: gpt-oss-20b, gpt-oss-120b and gemini 3.1 flash-lite each gave a valid score and a valid quote. gemini 3.5 gave a valid score and a 503 for the quote.
- a client's reply through a whole job: 3 agent replies, 7,277 tokens, 7.5 s, one draft. the run started on groq and moved to gemini.
- the same, stopped after 4 steps, with groq then cut off: gemini went on from the saved transcript, 6,971 tokens in all, 5.9 s, one draft.

## on the hosted app
`d03a817`, a few minutes after the deploy.
- a client's message through the agent, twice in one workspace: 10.3 and 13.8 s from posting it to the end of the run, first attempt both times, 8 saved steps and one new draft each. both moved between groq and gemini. most of the second was one 8.9 s score on gemini.
- `scripts/measure_hosted.py`, 4 approvals and 3 chases: approve to done 0.98 s and chase to drafted 1.98 s (medians). chase was 1.99 s before; it does not use the loop.
- first `/health` after a quiet spell, one sample each: 4.3 s before, 1.9 s after (25 minutes idle). the next requests took 0.11 to 0.14 s both ways. how long the old one had been idle was not controlled, so take it as a direction.

## not measured
- the cost of saving a step on the hosted app. it is one short transaction per message.
- openrouter with this loop.
