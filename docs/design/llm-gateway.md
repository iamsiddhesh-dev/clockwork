# llm gateway

every model call goes through one gateway. it picks a provider with room, counts what the call used, and says something useful when nobody can answer. code: `llm/`, `models.py`, `retry.py`, `db/019_*.sql`, `db/021_*.sql`. decisions: [adr-0002](../adr/0002-provider-fallback.md), [adr-0011](../adr/0011-llm-gateway.md), [adr-0013](../adr/0013-when-capacity-runs-low.md).

## the problem
the free tiers are small: groq gives 10 requests a minute and 100 a day for each model. on serverless many copies of the api run at once, and none of them knows what the others have used. asking and being refused wastes time, and the refusals can count too.

so the counts live in postgres, and a call books its share before it is sent.

## one call

```mermaid
flowchart TD
    call["call for a role"] --> next{"next model<br/>in the chain?"}
    next -->|yes| reserve["reserve in postgres<br/>1 request + estimated tokens"]
    reserve -->|"no room, or left alone"| note["remember how long to wait"]
    note --> next
    reserve -->|booked| send["send, 90 s limit"]
    send -->|answered| settle["settle: correct the estimate<br/>from real use"]
    settle --> done([answer])
    send -->|failed| fail["settle as failed"]
    fail --> next
    next -->|"no, and someone will have room"| wait([wait this many seconds])
    next -->|"no, and nobody will"| error([the last error])
```

## who is asked

| role | does | order |
|---|---|---|
| orchestrator | runs the agent loop | groq gpt-oss-120b, gemini flash-lite, openrouter |
| reader | reads a github profile and portfolio at setup | the same |
| writer | pitches, replies, quotes, reminders | groq gpt-oss-20b, gemini flash-lite, openrouter |
| extractor | scores, qualifying, requirements | gemini flash-lite, groq gpt-oss-20b, openrouter |

a provider without a key is left out. two versions of gemini flash-lite are tried, each with its own allowance.

**a client's words take a shorter path.** gemini's free tier may train on what it is sent, so once a run has read an email or a form message its chain is groq and then openrouter, which is told to use only hosts that do not collect data. this is checked again at each call, not only when the chain is built.

## the budgets
each limit is a token bucket: it holds up to the limit and refills steadily, except the daily limits of gemini and openrouter, which refill at midnight where the provider counts its days. one row in `llm_budget` stands for one allowance, and `llm_bucket` holds its buckets.

`llm_reserve` locks that row, refills by the time passed, and takes from every bucket or from none. the clock is read after the lock, so time spent waiting for it counts as refill. a call that could never fit a full bucket gets `infinity`, which means go to the next model and do not wait.

`llm_settle` corrects the booking afterwards:

- tokens that were not used go back. a call that used more than its estimate leaves the bucket below zero, and the next one waits.
- a refusal (429 or 413) gives everything back. any other failure keeps the booking, because the provider may have counted it.
- when a provider says it has less left than we think, its number wins. when it says more, ours stays, since other calls may be on their way.
- a limit learned from a provider's reply is kept for 7 days.

if the settle itself is lost, the booking stands and refills with time. the count is off by the difference between the estimate and the real use.

**work nobody is waiting for stops first.** scheduled work may not touch the last 10% of a day's allowance, and batch work the last 30%. a person clicking a button can use all of it.

## the breaker
one row also remembers whether a provider is working.

```mermaid
stateDiagram-v2
    [*] --> closed
    closed --> open: failing
    open --> probing: 30 s later
    probing --> closed: it answered
    probing --> open: failed again
```

three failures in a row open it, or a single timeout or unusable answer. each failed probe doubles the wait, up to 10 minutes.

while probing, one call is let through and the rest go elsewhere. because the row is shared, one copy finding a provider down spares all the others. a refusal for being over a limit closes the breaker: a provider that can say no is up.

## when nobody has room
the gateway raises `ProvidersUnavailable` with the soonest time anyone will.

- **30 seconds or less:** the call waits and tries again, up to 3 attempts.
- **longer, in a job:** the job goes back to the queue until then, and no attempt is spent ([job queue](job-queue.md)).
- **over 2 minutes, for work that has a stand-in:** a reminder uses fixed wording, a fit score uses keywords and is capped at 40, a profile import skips the summary. each says no ai wrote it. replies, pitches and quotes have no stand-in, so they wait.

two more limits sit above the providers. past a daily spend ($5 by default) the orchestrator moves to the writer's cheaper models. a demo workspace gets 18 model requests a day and all demos together 60, given back when no model answers ([adr-0019](../adr/0019-demo-limit.md)).

## answers in a shape
structured output is a forced call to a tool whose arguments are the schema. an answer that does not fit is sent back once with the error. identical calls are answered from a cache for 7 days, per workspace, as long as the model that answered is still in the chain.

## numbers
from [docs/perf/llm-gateway.md](../perf/llm-gateway.md) and [docs/perf/degradation.md](../perf/degradation.md), against fake providers.

- six processes sharing one allowance: calls refused by the provider went from 6 to 0.
- a provider that keeps failing was called 6 times instead of 30.
- through an hour with every provider out, 3 of 4 jobs used to die. now none do.

## limits
- the estimate is characters divided by four, plus a guess at the answer for each role.
- gemini does not publish its free daily limit, so that one is learned by being refused.
- every reserve on one model waits for the same row. at tens of calls a minute that is nothing. at thousands it would need splitting.
