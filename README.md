<p align="center">
  <a href="https://clockwork-live.vercel.app"><img src="docs/images/front.png" width="100%" alt="Clockwork's front page: the business side of freelancing, run on your yes."></a>
</p>

# Clockwork

**An AI agent that runs the business side of freelancing. It finds work, writes the pitches, quotes, invoices and reminders, and follows up by itself. Nothing reaches a client until you say yes.**

[![ci](https://github.com/iamsiddhesh-dev/clockwork/actions/workflows/ci.yml/badge.svg)](https://github.com/iamsiddhesh-dev/clockwork/actions/workflows/ci.yml)

### [Try the live demo](https://clockwork-live.vercel.app)

One click, no sign-up. You get your own workspace with clients, leads and an overdue invoice in it.

![A payment reminder is opened from Today and approved, an undo appears, and the next letter, a quote, comes up.](docs/images/approve.gif)

A reminder is read and approved, and can still be taken back. Then the next letter comes up.

## Why it exists

Freelancers are paid for client work, and lose hours to everything around it: finding leads, answering, quoting, invoicing, chasing. One described what they need to me as "track, add reminders, plan invoices, and chase if overdue."

Most tools for this wait to be used. Clockwork does the work, comes back when something is due, and asks before anything goes out.

## From lead to paid

**1. It finds work and scores it against yours.** Postings come from Hacker News, Remotive and RemoteOK. A score has to point at your own projects and skills, and code drops the reasons that don't.

![A lead with a fit score of 74, the reasons it fits and what to watch for.](docs/images/lead.png)

**2. It writes, and you decide.** Pitch, reply, quote, invoice: each one waits with its reason and what a yes will do. Totals and dates are worked out in code, never by a model.

![A client's page: a quote for $8,550 waiting to be approved, edited or rejected.](docs/images/client.png)

**3. It comes back by itself.** A quiet client gets a nudge and a late invoice gets a firmer reminder, each waiting for your yes.

![Money: $4,750 to collect on one invoice, 14 days late, with the third reminder ready.](docs/images/money.png)

**4. You can see everything it did.** Every run is kept step by step, with the model that answered and what it cost.

![One run of the agent: each step, the model used, the tokens and the cost.](docs/images/run.png)

It works on a phone too.

<p>
  <img src="docs/images/phone-today.png" width="32%" alt="Today on a phone: two things need you.">
  <img src="docs/images/phone-client.png" width="32%" alt="A quote waiting for approval on a phone.">
  <img src="docs/images/phone-money.png" width="32%" alt="Money on a phone: one invoice 14 days late.">
</p>

## The hard parts

Calling a model is the easy bit. These are the problems that took the engineering, each with a measured result.

| Problem | What I built | Before | After |
|---|---|---|---|
| A server can die right after an email goes out, and the retry sends it again | [An outbox that sends through a Gmail draft](docs/design/outbox.md), which can only be sent once | 2 emails | **1** |
| A client's email can carry orders for the agent | [Runs set off by a client get 5 of the 12 tools](docs/design/agent-loop.md), limited to that conversation | 11 of 11 orders carried out | **0** |
| A run killed halfway starts again and pays for every model call twice | [My own agent loop](docs/design/agent-loop.md), which picks up from the last saved step | 26 extra calls | **7** |
| Free model limits are shared by servers that can't see each other | [A gateway that counts the allowance in Postgres](docs/design/llm-gateway.md) before each call | 6 of 30 calls refused | **0** |
| Every model provider can be out at once | [Work waits or falls back](docs/design/llm-gateway.md), and says so | 3 of 4 jobs lost | **0** |
| Serverless hosting has no process to wake up when a follow-up is due | [A job queue in Postgres](docs/design/job-queue.md) that wakes the server itself | every 4.4 hours | **every minute** |

Most of these ran on a local stack against stand-in services, so a crash or an outage could be repeated exactly. [How each was measured](docs/measurements.md), and what was not.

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

- **The approval gate is code, not a prompt.** The agent's tools can only leave a draft. One separate module sends, and it runs after a person's yes.
- **Postgres is the database, the queue, the outbox and the rate limiter.** Work commits together with the data it changes, and there is nothing else to run.
- **Workspaces are kept apart twice:** by every query, and again by row level security in the database.
- **It all runs on free tiers.**

**Read more:** [the design in one page](docs/design/hld.md) · [decisions, each with what was rejected](docs/adr/README.md) · [sign-in and row level security](docs/design/auth-and-rls.md) · [how many people it can hold](docs/capacity.md)

**Built with:** Python, FastAPI, Postgres, Supabase, TypeScript, Next.js, React, Tailwind CSS, Docker, GitHub Actions, Vercel, Sentry

## How it is tested

- **Against a real Postgres**, on every change: simultaneous clicks, one workspace trying to read another, a worker killed at nine points while sending one email.
- **Against the real models:** 23 situations, such as a client asking for a price, spam, or an email posing as the system. 22 passed the first time. The one that failed passed after a prompt change ([scorecard](docs/measurements.md#does-the-agent-do-the-right-thing)).
- **Under load**, against a stand-in model: one worker finished 1.2 agent jobs a second as it is set up, and up to 7 with more jobs at once. The free models run out long before that.

## What it does not do

- **Only I can connect Gmail on the live site.** Opening that to everyone needs a yearly Google security assessment. For everyone else, approving records the message and you send it yourself.
- **The free models are the ceiling:** by calculation about 33 client replies a day, or 7 freelancers using it daily. A client's words never go to Gemini, whose free tier may train on them.
- **No payments and no tax.** You mark an invoice as paid by hand.

## Run it yourself

You need Docker, a free Supabase project for sign-in, and one free key from Groq, Gemini or OpenRouter.

```bash
git clone https://github.com/iamsiddhesh-dev/clockwork && cd clockwork
cp apps/agent/.env.example apps/agent/.env          # SUPABASE_URL and one model key
cp apps/web/.env.example apps/web/.env.local        # SUPABASE_URL and SUPABASE_ANON_KEY
docker compose up --build                           # then open http://localhost:3000
```

Running without Docker, tests, deployment and the code layout are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

---

Designed and built by **Siddhesh Kasat** ([GitHub](https://github.com/iamsiddhesh-dev) · [X](https://x.com/__iamsiddhesh__)). MIT licence.
