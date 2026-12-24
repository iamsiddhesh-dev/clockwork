# high-level design

how clockwork is put together and why. each part with moving pieces has its own page: [job queue](job-queue.md), [llm gateway](llm-gateway.md), [agent loop](agent-loop.md), [outbox](outbox.md), [auth and rls](auth-and-rls.md). decisions with their rejected alternatives are in [docs/adr](../adr), results in [measurements](../measurements.md).

## what it has to do
a freelancer finds leads, pitches, replies, quotes, invoices and chases payment. clockwork drafts all of it, comes back on its own when something is due, and sends nothing until the freelancer says yes.

what shapes the design:

- **nothing reaches a client without a person's yes.** this is a rule in the code, not in a prompt.
- **free tiers only.** the api is serverless, so no process stays up and one request lives at most 300 seconds. the models allow about 200 groq requests a day.
- **work outlives requests.** a run takes tens of seconds, a follow-up is due in days, and a server can die in the middle of either.
- **an email must go out once**, though the job that sends it can run more than once.
- **strangers write to it.** a client's email and a public form both end up in front of a model.
- **many freelancers share one database.** one must never see another's rows.

## the parts

```mermaid
flowchart TB
    person([freelancer])
    client([client])

    subgraph vercel [vercel]
        web["web app<br/>next.js"]
        api["api and worker<br/>fastapi, one codebase"]
    end

    subgraph supabase [supabase]
        auth["auth<br/>magic link, anonymous demo"]
        pg[("postgres<br/>data, job queue, outbox,<br/>transcripts, model budgets")]
        cron["pg_cron and pg_net<br/>wake the worker"]
        rt["realtime<br/>which table changed"]
    end

    models["groq, gemini, openrouter"]
    gmail["gmail"]
    out["job boards, github,<br/>portfolio sites"]

    person --> web
    client -->|intake form| web
    web -->|session| auth
    web -->|"rest and sse, bearer token"| api
    api --> pg
    cron -->|drain| api
    pg --- cron
    pg --- rt
    rt -.->|refresh hint| web
    api --> models
    api -->|"approved letters, replies to them"| gmail
    gmail <--> client
    api --> out
```

| part | what it is | code |
|---|---|---|
| web app | next.js 16 on vercel. holds the session in httpOnly cookies and calls the api from the browser with a short-lived token | `apps/web` |
| api | fastapi. checks the token, reads and writes, and queues anything slow | `apps/agent/src/clockwork/api.py` |
| worker | the same code, run as `POST /internal/worker/drain` on vercel or as a process anywhere else | `worker.py` |
| postgres | the only store. also the queue, the outbox, the lock manager and the rate limiter | `apps/agent/db`, `repo/` |
| models | three providers behind one gateway | `llm/` |

there is no redis, no message broker and no agent framework. postgres does each of those jobs well enough at this size, and work that shares a transaction with the data it changes cannot disagree with it ([adr-0001](../adr/0001-serverless-with-postgres-queue.md), [adr-0012](../adr/0012-agent-loop.md)).

## one reply, end to end
the path that uses every part: a client answers, clockwork drafts a reply, the freelancer approves it.

```mermaid
sequenceDiagram
    autonumber
    actor C as client
    participant G as gmail
    participant W as worker
    participant P as postgres
    participant M as models
    actor F as freelancer
    participant A as api

    C->>G: answers an email
    W->>G: check mail, every 5 minutes
    W->>P: message saved, agent run queued (one transaction)
    W->>P: lease the run
    loop until the agent is done
        W->>M: transcript so far
        M-->>W: a tool call
        W->>P: the tool's writes and its answer (one transaction)
    end
    Note over P: a draft is waiting in approvals
    F->>A: approve
    A->>P: held for ten seconds, job queued
    Note over F,P: undo works until the job starts
    W->>P: changes carried out, letter in the outbox (one transaction)
    W->>G: create a draft, then send that draft
    W->>P: letter marked sent
    G->>C: the reply
```

without gmail connected, the last steps record the letter and the freelancer sends it.

## rules the code keeps
1. **drafting and sending are apart.** a tool can only write a pending approval. one module, the executor, adds letters to the outbox, and it runs after a person's yes. `outbox.approval_id` is required and unique ([outbox](outbox.md)).
2. **a slow thing is a job.** the api answers `202` with a run id, and the page follows the run ([job queue](job-queue.md)).
3. **a write and the note that it happened commit together.** this holds for a tool's answer, an outbox letter, an idempotency key and a job's result.
4. **every job may run twice.** a lease gives each attempt a number, and a worker that has lost its lease cannot save.
5. **every query has a scope.** a connection with no workspace set raises an error. row level security in postgres checks it again ([auth and rls](auth-and-rls.md)).
6. **whoever wrote the words decides the tools.** a run set off by a client's message gets five tools, all limited to that conversation.
7. **money is arithmetic in python.** a model proposes line items. totals, invoice numbers and due dates are computed.
8. **only a person records a yes from a client or a payment.** no tool can.

## time
whatever a workspace sees or schedules reads the time through `clock.now()`, which adds that workspace's offset. leases, model allowances and the ops page use real time. the demo uses this to jump three or seven days and let real check-ins come due.

a `task` says what is due and when. a `job` is one execution. in any minute with work to do, pg_cron turns due tasks into jobs and calls the api. a job someone is waiting for does not wait for that minute: a trigger calls the api as the job is written. a github action every two hours is the backup.

## the page stays current
- one run is followed over server-sent events. the api polls postgres and streams new steps for 50 seconds, then the browser reconnects from the last one it saw.
- today, approvals and activity listen on a private realtime channel. a message names the table that changed and carries no data, and the page fetches again through the api. polling takes over if the channel drops ([adr-0020](../adr/0020-live-updates.md)).

## what a stranger can reach
the intake form is public, so each message passes these in order, cheapest first: a size limit, a limit per sender, cloudflare turnstile, a limit per workspace, rules in code, one small model call, and only then the agent ([adr-0016](../adr/0016-intake-protection.md)). what is judged spam is kept and can be overruled.

email is narrower. only answers to letters clockwork sent are opened, matched by gmail thread or message id from the headers ([adr-0015](../adr/0015-gmail-receive.md)). a client's words go only to groq and openrouter, never to gemini, whose free tier may train on them.

## when something breaks

| what fails | what happens |
|---|---|
| the server dies during a run | the lease runs out in 30 seconds, and the next worker goes on from the last saved step. the model call in flight is paid for again |
| a provider is rate limited | the gateway knows before asking and uses another. if none has room, the job waits without using up a retry |
| a provider is down | after three failures it is left alone, and one test call at a time decides when it is back |
| the server dies after an email went out | the retry finds the draft gone and the letter among recent sent mail, and records it. no second email |
| a response is lost on the way back | the browser repeats the request with the same `Idempotency-Key` and gets the first answer |
| a job fails for good | it stays in a list on activity, with its error and a retry button |
| pg_cron stops | the github action still drains the queue every two hours |
| postgres is down | everything stops. there is one database |

## how big it gets
model requests run out long before anything else. 200 groq requests a day is about 33 client replies, or about 7 freelancers using it daily. that is arithmetic from an assumed day, not a measurement ([capacity](../capacity.md)). the api and the worker were load tested well past that ([load](../measurements.md#how-much-it-takes)).

## what would change with a budget
- a paid model tier, before anything else. it moves the ceiling, and the gateway only needs new budget rows.
- google's yearly security assessment, so everyone can connect gmail and not just the owner.
- a worker that is always on. it exists (`python -m clockwork.worker`) and wakes on postgres notify, which the hosted transaction pooler does not support.
