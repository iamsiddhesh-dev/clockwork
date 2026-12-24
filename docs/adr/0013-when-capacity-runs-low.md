# adr-0013: what gives way when the free allowance runs low

status: accepted · date: 2026-12-22

## context
the gateway (adr-0011) knows what is left of each allowance and says how long until there is room. nothing used that beyond one job's retries. a job that found no model spent one of its five attempts each time, so an hour without capacity left three of four queued jobs dead. a scoring run that met a long wait finished as "succeeded" with nothing scored. and every caller was equal: with six requests left of a day, a scoring run took all six, and the reminder and pitch someone was waiting for got none (`docs/measurements.md`).

## decision
- **who may spend the last of a day.** `llm_reserve` takes the share of each *day* limit the caller must leave: 30% for bulk scoring, 10% for a scheduled check-in, nothing for work a person asked for. the job's kind says which it is. minute limits are not held back.
- **a wait for a model is not an attempt.** the job goes back to the queue for as long as the providers say, with `max_attempts` raised by one. `attempts` only goes up, because it is the lease's fence. this lasts 48 hours from when the job was queued, then capacity errors count like any other.
- **the run says so.** it stays open, with a step saying it is waiting and for about how long, and each model call records who was passed over and why.
- **a stand-in where one is honest.** for waits over two minutes only:
  - a payment reminder is written from a fixed template, one per rung of the ladder, and waits for approval like any other, saying it is not ai-written;
  - a posting is placed by the skills it names, capped at 40 and labelled "not ai-scored". it still counts as unscored, is never auto-pitched, and is rescored when a model has room;
  - a github import lists the repositories without summarising them.
  everything else waits: a reply, a pitch and a quote are judgement, and a bad one costs more than a late one.
- **an answer to a question that only reads is kept for a week** (requirements, lead qualification, profile import), per workspace, keyed by role, prompt and schema, and used only if the model that wrote it is still in that role's chain.

## rejected alternatives
- **a separate budget per priority.** reserving fixed slices would strand them: an unused batch slice is no use to anyone. a floor lets urgent work use everything.
- **deciding in python from a read of what is left.** two callers would read the same number. the floor is checked under the same row lock as the reservation.
- **a "deferred" job status, or a fifth column for waits.** the queue already runs a job after a time. raising `max_attempts` needed no schema change and keeps every query as it was.
- **lowering `attempts`.** a worker holding the old number could then close somebody else's lease.
- **finishing the scoring run and queueing a second job to rescore.** two runs to read for one click, and the second needs its own guard against being queued twice.
- **a stand-in for replies and pitches.** "thanks, i'll get back to you" in the freelancer's name is worse than an hour's delay.
- **one cache for all workspaces.** it would hit more, and tell one workspace what another had asked.
- **caching scoring batches.** a batch that came back with a posting missing would be served the same gap for a week.

## consequences
- the shares are choices, not measurements. of a hundred requests a day, check-ins stop with 10 left and scoring with 30; the trace and `llm_bucket` will show whether that is right.
- with groq's trickle refill, held-back scoring creeps forward a request at a time as the day allows.
- a run can sit open for hours. its trace says why.
- a scheduled payment check holds back like any check-in, so it can use the template while a button press would still get the model.
- there are three priorities and not a fourth for approvals: approving sends a stored draft and makes no model call, so there was nothing to rank.
- an answer is looked up before the model's room is checked, so a cached one is served even when every provider is spent.
