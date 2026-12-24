# Clockwork

**An agent that runs the business half of freelancing: finding work, pitching, replying, quoting, invoicing and chasing payment. It comes back on its own when something is due, and nothing reaches a client until you say yes.**

**[Live site](https://clockwork-live.vercel.app)** · **[Design](docs/design/hld.md)** · **[Decisions](docs/adr)** · **[Measurements](docs/perf)**

![A payment reminder is opened from Today and approved, an undo appears, and the next letter, a quote, comes up.](docs/images/approve.gif)

The demo workspace: a reminder is read, approved and can still be taken back. Then the next letter.

## The problem

Freelancers are paid for client work, but they also have to run the business around it: finding leads, keeping track of every conversation, following up, writing quotes, chasing invoices. A freelancer described what they need to me as "track, add reminders, plan invoices, and chase if overdue."

Most tools for this are a CRM that waits to be asked. Clockwork does the work, checks back by itself, and asks before anything goes out.

## What it does

1. **Finds work.** It pulls postings from Hacker News "Who is hiring", Remotive and RemoteOK, and checks that links are still open.
2. **Scores each lead against your own work.** It reads your GitHub and portfolio, and every reason for a score must cite one of your projects or skills. Code drops citations that don't match and caps scores that have none.
3. **Drafts the pitch, the reply and the quote.** Clients answer by email, through your public intake form, or you paste in what they said.
4. **Invoices and chases.** Totals, invoice numbers and due dates are computed in Python, never by a model. Each reminder is firmer than the last.
5. **Follows up by itself.** Every pitch, reply, quote and invoice schedules a check-in. When it comes due, the agent looks at what happened and drafts a nudge only if one is needed.
6. **Asks first.** Everything meant for a client waits in Approvals with the text and the reason. A yes can be taken back for ten seconds.

| A client: the letter waiting for your yes | Leads, scored against your work |
|---|---|
| ![A client's page with a quote waiting to be approved, edited or rejected.](docs/images/client.png) | ![Four leads, each with a fit score out of 100.](docs/images/leads.png) |

## Try it

No sign-up needed. A wide window is best.

1. Open the **[live site](https://clockwork-live.vercel.app)** and press **Try the demo**. You get your own workspace with sample leads, clients, quotes and an overdue invoice.
2. In **Leads**, open one and read the reasons behind its score. Press **Write a pitch**.
3. In **Approvals**, read the pitch and approve it. The demo has no Gmail connected, so the pitch is recorded and not sent. It can take a minute to show under **Clients**.
4. In **Clients**, open a conversation, press **Add a reply they sent elsewhere**, paste a made-up answer asking for a price, and press **Add reply**. The agent reads it and drafts an answer.
5. Press **7 days** beside **Jump ahead**. Check-ins that come due in that week really run, and what they draft appears in **Approvals**.
6. Open **Activity** to see what each run did, step by step.

The models run on free tiers and all demos share a small part of them. If the day's share is used up, the app says so.

## How it works

```mermaid
flowchart LR
    you([freelancer]) --> web["web app<br/>next.js on vercel"]
    client([client]) -->|intake form| web
    web -->|"rest, live updates"| api["api and worker<br/>fastapi on vercel"]
    api <--> pg[("postgres on supabase<br/>data, job queue, outbox,<br/>transcripts, model budgets")]
    pg -->|"wakes the worker"| api
    api --> llm["groq, gemini,<br/>openrouter"]
    api <-->|"approved letters,<br/>replies to them"| gmail[gmail]
    gmail <--> client
```

A click that needs a model becomes a job and the page follows it live. When something falls due, Postgres wakes the worker itself. The agent reads the situation, picks from a small set of tools, and can only leave a draft. After you approve, a separate piece of code carries it out.

| Design | What it covers |
|---|---|
| [High-level design](docs/design/hld.md) | the parts, one reply from end to end, what happens when each thing breaks |
| [Job queue](docs/design/job-queue.md) | leases, fencing, retries, waking a serverless worker |
| [LLM gateway](docs/design/llm-gateway.md) | sharing free allowances across servers, fallback, circuit breaker |
| [Agent loop](docs/design/agent-loop.md) | picking up a run where a dead server left it |
| [Approvals and outbox](docs/design/outbox.md) | how a yes becomes one email, and not two |
| [Auth and RLS](docs/design/auth-and-rls.md) | sign-in, and keeping workspaces apart |

## Key decisions

- **The approval gate is code, not a prompt.** Tools can only write a pending approval. One module sends, and it runs after a person's yes.
- **Postgres is the queue, the outbox and the rate limiter.** Work commits together with the data it changes, and there is nothing else to run ([why](docs/adr/0001-serverless-with-postgres-queue.md)).
- **My own agent loop, no framework.** A tool's writes and its answer have to commit in one transaction, and the framework had no place for that ([why](docs/adr/0012-agent-loop.md)).
- **Count the allowance before calling.** What is left of each free tier lives in Postgres, so servers don't learn a limit by being refused ([why](docs/adr/0011-llm-gateway.md)).
- **Email goes out as a draft first.** Gmail has no idempotency key, but a draft can only be sent once ([why](docs/adr/0014-gmail-send.md)).
- **A client's words get few tools.** A run set off by a client's message gets five of the twelve tools, all limited to that conversation, so an email cannot talk the agent into more ([why](docs/adr/0015-gmail-receive.md)).
- **When models run low, quality drops before the work does.** A reminder falls back to fixed wording and a score to keyword matching, both labelled. Replies and pitches wait ([why](docs/adr/0013-when-capacity-runs-low.md)).
- **Only a person records an acceptance or a payment.** No tool can.

## Numbers

Before and after each change. The linked page has the method and what was not measured. Most of these ran on a local stack against stand-in providers, so that a crash or an outage could be repeated.

| | Before | After |
|---|---|---|
| Extra model requests when a run is killed, summed over its 7 model calls | 26 | [7](docs/perf/agent-loop.md) |
| Emails a client gets if the server dies right after sending | 2 | [1](docs/perf/gmail-send.md) |
| Calls refused when six servers share one free allowance | 6 of 30 | [0](docs/perf/llm-gateway.md) |
| Jobs lost when every model is out for an hour | 3 of 4 | [0](docs/perf/degradation.md) |
| Forbidden actions carried out, from emails that ask for them | 11 of 11 | [0](docs/perf/gmail-receive.md) |
| Time between scheduler runs, median | 4.4 hours | [1 minute](docs/perf/jobs.md), as scheduled |
| Slowest click before the page got an answer | 19.6 s | [0.04 s](docs/perf/async-routes.md) |

The agent's behaviour is scored too: 23 situations run against the real models. 22 passed the first time. After a prompt change the one that failed passed too, with five others rerun beside it ([scorecard](docs/perf/evals.md)).

## Known limits

- **Only the owner can connect Gmail on the live site.** Opening it to everyone needs a yearly Google security assessment. For everyone else, approving records the message and you send it yourself.
- **Only answers to its own letters are read.** Mail in spam, automatic replies and anything you type in Gmail yourself are not picked up. Paste those in.
- **Free models are the ceiling.** By calculation, about 33 client replies a day, or 7 freelancers using it daily ([the sums](docs/capacity.md)).
- **A client's words never go to Gemini,** because its free tier may train on them. That leaves two providers for replies.
- **No payment processor and no tax handling.** You mark an invoice as paid by hand.
- **One database, one region.** If it is down, so is Clockwork.

## Run it locally

You need Python 3.14, Node 22, a Supabase project for sign-in, and a free key for Groq, Gemini or OpenRouter. One key is enough.

```bash
# database and api. fill in .env before the migrate step
cd apps/agent
cp .env.example .env
pip install -r requirements-dev.txt
set -a && . ./.env && set +a
python scripts/migrate.py
PYTHONPATH=src uvicorn app:app --port 8000

# worker, in a second terminal
cd apps/agent && PYTHONPATH=src python -m clockwork.worker

# web app, in a third
cd apps/web && cp .env.example .env.local && npm install && npm run dev
```

Or run `docker compose up --build` to have Postgres, the API, the worker and the web app started for you. It still needs both env files' Supabase values for sign-in.

Tests, deployment and code layout are in **[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)**. The story behind each change, with what went wrong, is in **[docs/journal](docs/journal)**.

## Licence

MIT, see [LICENSE](LICENSE). Clockwork began as an entry in the Agents for Humans hackathon.
