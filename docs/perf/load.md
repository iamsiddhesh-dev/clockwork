# how much the api and the worker take

measured 2026-12-23 with `apps/agent/scripts/load/run.py` on `compose.load.yaml`: a laptop with 4 logical processors, docker desktop with 3.8 GB. the api and the worker each had one processor, postgres two. every model was `scripts/load/fake.py`, answering after 1.2 s give or take a quarter. 20 workspaces.

these are ceilings of the app on this machine, not of the hosted deployment, and not of the free models (`docs/capacity.md`).

## agent jobs: a client's reply, from posted to drafted

replies are posted as fast as the api takes them; each queues one agent run of about 5 model calls (four by the agent, one to score, one to draft, less when a score is cached).

| lanes | replies | jobs a second | one job, p50 / p95 | waited for a lane, p50 / p95 | worker cores |
|---|---|---|---|---|---|
| 2 (before) | 60 | 0.29, 0.29 | 6.7 / 7.9 s | 104 / 188 s | 0.03 |
| 4 | 240 | 0.61 | 6.5 / 7.8 s | 193 / 368 s | 0.06 |
| 8 (the default now) | 240, two runs | 1.22, 1.22 | 6.4 / 7.5 s | 94 / 178 s | 0.12 |
| 16 | 240 | 2.36 | 6.5 / 7.9 s | 46 / 88 s | 0.24 |
| 32 | 240, 720 | 4.23, 4.37 | 6.8 / 9.7 s | | 0.48 |
| 64 | 720, three runs | 4.60, 6.33, 7.16 | 8.0 to 12.7 / 13 to 23 s | | 0.68 to 0.78 |

waits are for a burst, so they depend on how many were posted: compare them within one size of burst.

- **first bottleneck: the lanes.** two lanes, one job each, and a job is mostly waiting. jobs queued while the worker used 3% of its processor. throughput then rose with the lanes, in step, to 16.
- **next: the worker's processor.** a job costs it about 110 ms. at 64 lanes it was held at its limit in 29% of 100 ms periods; the api and postgres never were. that puts the ceiling near 9 jobs a second for one worker processor; 7.16 was the most measured.
- **not the connection pool.** postgres rarely ran more than 6 statements at once, so the pool of 5 looked like the limit. with 20 the same run gave 3.56 jobs a second and no sign of gain. one run on a noisy machine: it says the pool is not the thing to raise first, and no more.
- the two statements every model call makes on shared rows (reserving capacity, counting the call) are the database's largest cost, and it grows as calls overlap: 1.2 s of statement time for 320 calls at 2 lanes, over 100 s for 3,660 at 64. it has not bound yet. it would be next after the worker's processor.
- a job adds about 15 KB to the database with the fake's short messages.

## page reads

`/summary`, `/overview`, `/approvals` and `/threads` in turn, signed in, at a steady rate for 30 s. each figure is the median of three such runs. `/overview` was removed since, having no page left that read it, and the script reads `/today` in its place: a new run is not comparable with this one.

| asked a second | served | p50 | p95 | api cores | db cores | api processor a request |
|---|---|---|---|---|---|---|
| 20 | 20.0 | 13 ms | 29 ms | 0.19 | 0.16 | 9.5 ms |
| 40 | 40.0 | 9 ms | 34 ms | 0.31 | 0.22 | 7.8 ms |
| 60 | 60.0 | 9 ms | 29 ms | 0.44 | 0.30 | 7.4 ms |
| 80 | 80.0 | 13 ms | 64 ms | 0.71 | 0.43 | 8.9 ms |
| 100 | 92.2 | 1,663 ms | 3,069 ms | 1.06 | 0.53 | 11.4 ms |

one api processor serves about 90 page reads a second, and the processor is what runs out. not changed: nothing this app does comes near it.

## how far to trust these

single runs on this machine could not be trusted. 40 reads a second gave a p95 of 38 ms in one run and 2,406 ms in another; the slow ones came while the laptop's own processor was at 100% (antivirus and search indexing). the same 64-lane test gave 4.60 and 7.16 jobs a second an hour apart. so reads are a median of three, and the job figures that matter are the low-lane ones, where the machine is mostly idle and the answer repeats.

## not measured

the hosted deployment: vercel's processor speed, its cold starts, the round trip to supabase from there, and how many drains it runs at once.
