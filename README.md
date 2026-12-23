# Clockwork

**An agent that runs the business half of freelancing: finding work, pitching, replying, quoting, invoicing and chasing payment, on its own schedule, with a human approving everything that reaches a client.**

**[Live demo](https://clockwork-live.vercel.app)** · **[Architecture](docs/architecture.svg)** · Built for the Agents for Humans hackathon, Professional Agents track.

---

## The problem

Freelancers are paid for client work, but they also have to run the business around it: finding leads, keeping track of every conversation, remembering to follow up, writing quotes, and chasing unpaid invoices. A freelancer described what they need to me as: "track, add reminders, plan invoices, and chase if overdue."

Most tools for this are a CRM that waits to be asked. Clockwork is an agent that does the work itself, checks back on its own schedule, and asks before anything goes out.

## What it does

```
Source → Score → Pitch → Reply → Quote → Invoice → Chase → Paid
```

1. **Finds work.** It pulls contract and freelance postings from Hacker News "Who is hiring", Remotive and RemoteOK, and checks posting links are still open before scoring.
2. **Scores each lead against your own work.** It reads your GitHub and portfolio site at setup, then scores each lead 0–100. Every reason must cite one of your projects or skills; code drops citations that don't match and caps unsupported scores. Reasons that cite a project link to it.
3. **Drafts a pitch** when you choose a lead.
4. **Handles the reply.** A client writes in through your public intake form or answers an email you sent from Gmail, or you paste their reply into the conversation. The agent qualifies the lead and drafts your answer, plus a quote when one is needed. A form message that looks like spam is kept aside instead.
5. **Quotes, invoices and chases.** Line items come from the model; totals, invoice numbers and due dates are calculated in Python. No invoice until you record that the client accepted. Overdue invoices get a reminder whose tone escalates each time.
6. **Follows up by itself.** Drafting a pitch or reply, or sending a quote or invoice, schedules a check-in. When it's due, the agent runs with no one present and nudges only if the client hasn't answered. A check-in waits while a drafted reply is still unapproved, and a payment check drafts a reminder once an invoice is overdue.
7. **Asks first.** Every client-facing action waits in an Approval Inbox with the text, the reason, what it read, and what will change.
8. **Shows its work.** Every run has a trace of its model calls, tool calls, steps and cost.

## Try it

Use a wide browser window.

1. Open the **[live demo](https://clockwork-live.vercel.app)** and set up a workspace: name, title, email, time zone, skills, rate, and a GitHub or portfolio link. Press **Find me work**. Setup takes about 1–2 minutes and opens **Today**.
2. Open **Leads**. Each reason on a scored lead cites one of your projects and links to it.
3. Press **Draft a pitch** on a lead and approve it in **Approvals**. A yes can be taken back for ten seconds.
4. In **Clients**, open the new conversation, paste a made-up client reply asking for a quote, and press **Add reply**. The agent qualifies the lead and drafts a reply.
5. On **Money**, press **Draft quote** if the agent didn't already draft one. Approve the quote, press **Client accepted**, then **Raise invoice**, and approve the invoice.
6. Press **7 days** beside **Jump ahead** at the top and wait until it says how many check-ins came due, then **7 days** and **3 days** again to pass the due date. A payment reminder appears in **Approvals**.
7. Open **Activity** to see each run's steps, timings and cost.

Models run on free tiers. If a step reports a rate limit, wait a minute and retry.

## How it works

![Architecture](docs/architecture.svg)

- **Agent loop.** A client message, a pasted reply and scheduled check-ins call `run_agent()`, where the agent reads the situation and chooses tools.
- **Buttons.** Setup, find leads, score, pitch, quote, invoice and chase call the same tool code directly. Both paths are recorded as runs.
- **Reading replies.** With Gmail connected, the inbox is checked every 5 minutes for answers to letters Clockwork sent. Each lands on its conversation once and queues a draft. Other mail is told apart by its headers and never opened.
- **A client's words get few tools.** A run set off by a message or an email can read that conversation, qualify it, and draft a reply or a quote for approval, and nothing else, so an email cannot talk the agent into more ([why](docs/adr/0015-gmail-receive.md)).
- **Time trigger.** A due task becomes a job in a postgres queue (leases with `skip locked`, retries with backoff, a dead letter list). On Vercel, pg_cron calls a secret-protected `POST /internal/worker/drain` in any minute with work, and a trigger calls it at once for a job someone is waiting for; locally a worker process is woken by NOTIFY. Check-ins wake the agent; payment checks call the chase code directly, since there is no decision for a model to make. A virtual clock routes every time read through `clock.now()`, so the demo can move days ahead.
- **Approval gate in code.** Approval-gated tools have no code path that sends. They write a pending `approval` row, and a separate executor acts only after a human approves. It writes the message to an outbox in the same transaction as everything else the approval changes, and a job delivers it.
- **Picks up where it stopped.** Each step of an agent run is saved before the next, and a tool's writes commit together with its answer. A run whose server dies goes on from its last step, without paying for a model reply twice or drafting anything twice ([why](docs/adr/0012-agent-loop.md)).
- **Safe to repeat.** Writes that are one transaction take an `Idempotency-Key`, so the web app can retry after a lost response without approving or invoicing twice.

## The agent loop and its models

The loop is about 150 lines of its own code, with no agent framework ([why](docs/adr/0012-agent-loop.md)).

| Part | What it does |
|---|---|
| Tools | 12 typed functions, described to the model by their signatures and docstrings: `recall`, `get_thread`, `log_message`, `extract_requirements`, `qualify_lead`, `draft_reply`, `schedule_task`, `score_fit`, `draft_pitch`, `draft_quote`, `draft_invoice`, `chase_payment` |
| Structured output | Pydantic schemas for fit scores, lead qualification, requirement extraction, quote line items and the profile import; an answer that does not fit is sent back once |
| Trace | each model reply and tool call with its latency, tokens and cost, streamed live to the Run Trace |
| Failures | a tool that says no tells the model why; one that ran out of model allowance is tried again later, from that step |
| Gateway | models routed by role, free allowances shared across instances, fallback across providers (below) |

| Role | Tried first | Then | Job |
|---|---|---|---|
| Orchestrator | Groq gpt-oss-120b | Gemini, OpenRouter | runs the agent loop, picks tools |
| Reader | Groq gpt-oss-120b | Gemini, OpenRouter | reads GitHub and portfolio at setup |
| Writer | Groq gpt-oss-20b | Gemini, OpenRouter | pitches, replies, quotes, reminders |
| Extractor | Gemini Flash-Lite | Groq gpt-oss-20b, OpenRouter | fit scores, qualifying, requirements |

A client's own words, from Gmail or typed into the intake form, only go to providers that don't train on them: Groq, then OpenRouter. Gemini is skipped for that conversation.

A provider without a key is skipped. What is left of each free allowance is counted in Postgres, so a call goes to a provider with room for it instead of finding out by being refused, and one that is down is left alone until a single test call gets through ([why](docs/adr/0011-llm-gateway.md)).

When the allowance runs low, work nobody is waiting on stops first, and a job with no model to call waits for one instead of using up its retries. A payment reminder falls back to fixed wording and a fit score to keyword matching, each labelled as not written by AI. Replies, pitches and quotes wait ([why](docs/adr/0013-when-capacity-runs-low.md)).

Costs are logged per run. A daily spend cap switches the orchestrator to the writer's cheaper models and records that in the trace. I planned to use Amazon Bedrock, but my AWS account's quota increase wasn't approved during the hackathon, so Clockwork runs on free tiers.

## Design choices

- **Arithmetic in code.** Quote totals, invoice numbers and due dates are calculated in Python, never by the model.
- **The public form is guarded.** Limits per sender and per workspace, a size limit, a hidden field and Cloudflare Turnstile, then rules in code and one small model call before the agent sees anything ([why](docs/adr/0016-intake-protection.md)). What is judged spam is kept, and you can overrule it.
- **Errors are reported without their words.** Every log line carries the request, run and job ids, and what goes to Sentry is rebuilt from a list, so a client's message cannot ride along in an exception ([why](docs/adr/0017-logs-errors-and-the-ops-page.md)). An owner-only page shows the queue, the free models' allowances and how long approvals take.
- **Behaviour is scored, not only tested.** 23 situations (a reply, silence, a price question, spam, an order hidden in an email, an overdue invoice) run against the real models on demand ([latest scorecard](docs/perf/evals.md)).
- **Only a human records acceptance and payment.** No tool can mark a quote accepted or an invoice paid.
- **Fewer model calls.** Postings with a dead link, a stated budget under your floor or none of your skills are set aside in code, and the rest are scored five to a call.
- **Scores need evidence.** Citations are checked against a numbered list of the freelancer's real projects. Skills alone cap a score at 59; no valid evidence caps it at 40.
- **Greetings decided in code.** Job boards give usernames and company names, so pitches greet "Hi there," and whatever greeting the model writes is corrected before the draft reaches the Approval Inbox.
- **Closed postings can't be pitched.** Links are checked first. A board that blocks the check is recorded as "couldn't check", not "closed".
- **Ids are cleaned before lookups.** The model sometimes copies ids back with look-alike dash characters; every tool normalises them, after a live payment check missed an overdue invoice because of it.
- **No backend data on screen.** Approval cards, run traces and errors are shown in plain language, without ids, field names or raw JSON.

## Known limits

- **Sending needs your own Google app.** With Gmail connected, approved messages go out from your address, each with an opt-out link ([how it avoids sending twice](docs/adr/0014-gmail-send.md)). Opening that to everyone needs a yearly Google security assessment, so on the live site only the owner's account can connect. For everyone else, and for a client with no email address, approving records the message and you send it yourself.
- **Only answers to its own letters are read.** Mail in spam, automatic replies, bounces and anything you type back in Gmail yourself are not picked up. Paste those into the conversation.
- **Sign-in is by email link.** Supabase Auth sends a magic link; "Try the demo" signs in anonymously and opens a workspace with sample data. Sending links to anyone outside the Supabase project's team needs an SMTP sender configured.
- **No payment processor or tax handling.** Marking an invoice paid is a manual step.
- **Free-tier model limits.** The providers allow tens to hundreds of requests a day each; a busy day can use them all. Gemini's free tier also uses what you send to improve Google's products, so it is never sent a client's email or form message, which leaves about 30 replies a day on Groq. Worked through, the free stack holds about 7 freelancers using it daily ([the sums](docs/capacity.md)). The public demo has a smaller share of each day, so it cannot use it all up ([why](docs/adr/0019-demo-limit.md)).

## Run it locally

Needs Python 3.14, Node 22, a Supabase project and a key for Groq, Gemini or OpenRouter.

Run `apps/agent/db/*.sql` in the Supabase SQL editor, in order. Then, from the repo root:

```bash
# terminal 1 — agent API (fill in .env first)
cd apps/agent && cp .env.example .env && pip install -r requirements.txt
PYTHONPATH=src uvicorn app:app --port 8000

# terminal 2 — worker (due tasks and queued jobs)
cd apps/agent && PYTHONPATH=src python -m clockwork.worker

# terminal 3 — web app
cd apps/web && cp .env.example .env.local && npm install && npm run dev
```

Full setup, tests, Vercel deployment and code layout: **[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)**.

## Licence

MIT — see [LICENSE](LICENSE).
