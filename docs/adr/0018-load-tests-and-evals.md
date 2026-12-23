# adr-0018: load against a fake model, evals against the real ones, lanes for the worker

status: accepted · date: 2026-12-23

## context
two questions had no answer: how much can this take, and does the agent still do the right thing after a prompt or a model changes. the free models allow about a hundred requests a day each, so load cannot be put on them, and the tests use a scripted model that does what each test says.

measured on compose with a stand-in model taking 1.2 s a call: the worker finished 0.29 jobs a second while using 3% of its processor. it had two lanes, each running one job at a time, and a job is five model calls of waiting.

## decision
- load tests run a stack of their own (`compose.load.yaml`) where one process stands in for every model provider and for sign-in. a launcher swaps the provider addresses inside the process before starting the api or the worker. k6 makes the load.
- evals run the real free models through the real jobs and tools, and grade only what is left in the database: cards queued, tools called, enquiries held, words that must appear nowhere. they run by hand (`workflow_dispatch`), not on every push. ci runs the harness itself with scripted models.
- the long-running worker runs `WORKER_LANES` jobs at once on threads, 8 by default, one of them only for jobs a person is waiting for.

## rejected alternatives
- a `LLM_BASE_URL` setting for the fake: a deployment could then be told to send clients' words anywhere.
- an override file on top of `compose.yaml`: it loads `.env`, so a mistake would put real keys into a load test.
- a load generator of our own in python: more code to trust than the thing it measures.
- grading the drafts with a second model: spends the same scarce quota, and its verdict would need checking too.
- evals on every pull request: about 80 requests each time, from the allowance the live app uses.
- more worker processes: each brings its own pool and its own memory, to do what a thread does while it waits.
- asyncio in the worker: a rewrite of every handler and tool for the same waiting.

## consequences
- the ceiling is now the worker's processor, about 110 ms a job. past 32 lanes, adding lanes buys less and each job takes longer.
- each lane holds a database session to listen on. 8 lanes and the pool are 13, close to the 15 of supabase's free session pooler; more lanes need one shared listener first.
- the lanes matter only where the worker is a process (compose, a server). on vercel each urgent job calls its own drain.
- an eval label is a judgement. a failure may mean the label is wrong, and changing one needs the same care as changing a test.
- the fake calls the tools in the right order every time, so a load test says nothing about what a real model would do.
