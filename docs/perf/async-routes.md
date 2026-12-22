# slow routes: time to answer and time to done

date: 2026-12-22. before is `4fc744f`. after answers 202 and does the work in a job (docs/adr/0010-async-routes.md).

## how
`scripts/measure_async.py`: api in process against local postgres in docker on windows, real models on the free tiers, real job boards, a real github read. a throwaway workspace with a made-up freelancer clicks each route once. after a 202 the script runs the job itself, so "done" leaves out the wait to be picked up. seconds.

| click | answered before | after | done before | after | request round trips before | after |
|---|---|---|---|---|---|---|
| fetch leads | 4.47 | 0.03 | 4.47 | 7.64 | 36 | 9 |
| check links (40) | 19.57 | 0.04 | 19.57 | 23.23 | 18 | 9 |
| score 10 | 18.24 | 0.02 | 18.24 | 30.25 | 59 | 10 |
| draft a pitch | 1.50 | 0.02 | 1.50 | 1.01 | 29 | 10 |
| read my links | 2.97 | 0.02 | 2.97 | 3.71 | 16 | 9 |
| draft a quote | 1.84 | 0.03 | 1.84 | 1.61 | 32 | 12 |
| log a reply | 9.35 | 0.02 | 9.35 | 10.81 | 72 | 9 |
| intake form | 9.96 | 0.02 | 9.96 | 17.40 | 85 | 10 |

- "answered" and the round trips are what changed. they are the numbers to trust.
- "done" is one sample each, and it is the model, the job boards and 40 other people's web servers. it is not a measure of speed before or after.
- the scoring gap was checked, since 30 s against 18 s looks like a cost of the queue. it is not: the same day the old code took 41 s to score 10, and the new code 32 s with two model calls of 8 and 12 s and the 5 s pause between them. the job was picked up and had its postings chosen 0.17 s after the run opened.
- the first "after" run also hit a tokens-per-minute limit (groq, 8,000) and fell back.

## in a browser, local stack
every changed screen clicked through once with a worker running: quote, fetch, score ("scored 5 of 10" after the first batch), pitch, check links (37 s for 40 links that time), a logged reply, the intake form, reading github from settings, and onboarding's five stages. with the worker's model keys made invalid, a pitch said "couldn't draft the pitch" about 18 s after the click and the job appeared under "needs a retry".

## on the hosted app
`606f3b8`, after the deploy, one demo workspace clicked through in a browser. from the job row: `created_at` to `finished_at`, so it includes the wait to be picked up. seconds, one sample each.

| click | done |
|---|---|
| fetch leads (39 new) | 1.9 |
| read my links | 3.0 |
| draft a pitch | 8.0 |
| draft a quote | 8.1 |
| score 10 | 19.7 |
| intake form | 21.7 |
| log a reply | 29.5 |
| check links (40) | 34.0 |

- all eight jobs succeeded on the first attempt.
- not comparable with the local table: another machine and database, different model answers, and the pick-up is counted.

## not measured
- time to answer on the hosted app.
- repeated runs, local or hosted.
