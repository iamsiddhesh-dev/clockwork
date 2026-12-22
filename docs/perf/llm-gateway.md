# the model gateway: before and after

date: 2026-12-22. windows laptop, postgres in docker on the same machine.

## six instances sharing one allowance
`scripts/measure_gateway.py`: two fake providers on this machine, six processes, five calls each. the second provider always answers in 0.2 s. "before" ran main's code against the same fakes, two runs; "after" is two runs. both are warmed up first. the counts were the same in every run.

| first provider | | refused or failed | total of 30 calls | median call |
|---|---|---|---|---|
| allows 10 a minute | before | 6 | 7.8, 10.0 s | 0.24, 0.29 s |
| allows 10 a minute | after | 0 | 7.9, 8.0 s | 0.26, 0.26 s |
| down, 1 s to say so | before | 30 | 40.4, 40.6 s | 1.34, 1.35 s |
| down, 1 s to say so | after | 6 | 14.0, 14.6 s | 0.25, 0.27 s |

- both versions got all 10 allowed answers from the limited provider. before, each process had to be refused once to learn the limit.
- the 6 in the last row were already on their way when the breaker opened: one per process.
- an earlier "after" run without the warm-up showed first calls of 2 to 3 s. that was certificates and the first database connection, in six processes at once.

## the first model call in a process

| | before | after |
|---|---|---|
| building the first model, three fresh processes | 12.7, 12.8, 13.1 s | 0.5, 0.5, 0.6 s |

the difference is importing litellm. importing strands, about 3.6 s, happens earlier and has not changed.

## cost of counting
200 calls in a row: reserve 5 ms, settle 5 ms (medians; 7 to 8 ms at the 95th percentile).

## on real providers
- all 12 tools offered to gpt-oss-20b, gemini 3.5 and 3.1 flash-lite: each picked the right one. openrouter was rate limited upstream and could not be checked.
- the five structured outputs: all five valid on gemini 3.5. on 3.1, three valid, one 503 and one with no answer in 90 s.
- estimate against actual input tokens for the 12 tools: 1,745 against 1,187 (groq) and 1,567 (gemini).
- a client's reply through the whole job, twice, each ending in one draft waiting for approval. in the first, groq's minute ran short after three requests and the run finished on gemini without a refusal. in the second groq was cut off after one request on purpose, and gemini carried on from its transcript.

## on the hosted app
`89a23be`, a few minutes after the deploy, `scripts/measure_hosted.py` with four chases (one short groq call each). all jobs succeeded on the first attempt.

| chase, click to drafted | before (`docs/perf/idempotent-writes.md`) | after |
|---|---|---|
| first after a deploy | 7.5 s | 1.3 s |
| the others, median | 1.98 s | 1.99 s |

the first is one sample each, and this server had already been up for some minutes, though it had not called a model.

## not measured
- what counting costs on the hosted app, by itself.
- gemini 3.5's limits. 15 a minute is assumed from 3.1.
- whether openrouter counts a request it refuses.
