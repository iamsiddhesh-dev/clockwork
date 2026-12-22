# when the free allowance runs out

`scripts/measure_degradation.py`: real jobs, the real router and the allowance counts in postgres, against a provider faked in-process. local stack, 2026-12-22. before = `472fa7c`.

## every provider refuses for an hour

a payment reminder, a scoring run over 10 postings, a client message and a pitch are queued. each is picked up 6 times while the allowance is out, then it comes back.

| while out | before | after |
|---|---|---|
| jobs done · waiting · dead | 1 · 0 · 3 | 1 · 3 · 0 |
| drafts waiting for approval | 0 | 1 (template reminder) |
| postings with a score | 0 | 10, by keyword, labelled |
| model requests sent | 0 | 0 |

| once it is back | before | after |
|---|---|---|
| jobs done · dead | 1 · 3 | 4 · 0 |
| drafts waiting for approval | 0 | 3 |
| postings scored by a model | 0 | 10 |
| model requests | 0 | 7 |

the one job "done" before was the scoring run: "scored 0 against your profile, 10 failed".

## six requests left of the day's hundred

a scoring run over 30 postings is queued first, then a payment reminder and a pitch.

| | before | after |
|---|---|---|
| requests the scoring run took | 6 | 0 |
| reminder and pitch drafted | 0 | 2 |
| postings scored | 30 by a model | 30 by keyword, to be rescored |

the trade is plain: before, the scores were done and the two things someone was waiting for were not.

## the same requirements extracted twice

| | before | after |
|---|---|---|
| model requests | 2 | 1 |

## not measured
- against real providers. the refusals here are a 429 with `retry-after: 3600`.
- how often the cache hits in real use. the three cached questions repeat on a retry, a second look at an unchanged thread, or a second import.
