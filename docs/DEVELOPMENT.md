# Developing Clockwork

Setup, deployment and code layout. The product overview is in the [README](../README.md), and how the parts work is in [design](design/hld.md).

## Running locally

**Prerequisites:** Python 3.14, Node 22, a Supabase project, and a model key: Groq, Gemini (AI Studio) or OpenRouter. More than one lets a call fall back when a provider is rate limited.

### 1. Database

Put your project's Session pooler connection string in `apps/agent/.env` as `DATABASE_URL` (percent-encode any `@`, `%`, `#` or `/` in the password), then:

```bash
cd apps/agent
pip install -r requirements-dev.txt
set -a && . ./.env && set +a
python scripts/migrate.py            # applies db/*.sql once each
python scripts/migrate.py --status   # what is pending
```

The runner records what it applied in `schema_migrations`. It is meant for a new database: one that was built by pasting the files into the SQL editor has no record, and the runner would try to apply them again.

### Without a Supabase project

```bash
docker compose up --build
```

This runs Postgres, the migrations, the API, the worker and the web app. `apps/agent/.env` must exist; only the model keys are needed from it. Postgres is published on port 54322, because an installed Postgres usually holds 5432.

### 2. Backend

```bash
cd apps/agent
cp .env.example .env        # DATABASE_URL, model keys
python -m venv .venv && .venv/Scripts/activate
pip install -r requirements.txt
PYTHONPATH=src uvicorn app:app --port 8000   # app.py sets up the logs, then loads the api
PYTHONPATH=src python -m clockwork.worker   # in a second terminal: runs due tasks and queued jobs
```

### 3. Frontend

```bash
cd apps/web
cp .env.example .env.local  # API url, plus SUPABASE_URL and SUPABASE_ANON_KEY
npm install && npm run dev
```

Open `http://localhost:3000` and sign in. A new sign-in goes to onboarding. Locally, the worker picks up a queued job as soon as it is queued (postgres NOTIFY) and checks for due tasks every 30 seconds.

### Accounts

- Sign-in is Supabase Auth: a magic link, or **Try the demo**, an anonymous sign-in whose workspace is filled with sample data. A demo user can add an email in Settings to keep it.
- Sign-in uses the hosted Supabase project even when the data is local: the API checks tokens against that project's public keys (`SUPABASE_URL` in `apps/agent/.env`).
- The workspace id is the auth user's id. The session cookies are httpOnly; the browser gets a short-lived access token from `/auth/token`. See `docs/adr/0006-supabase-sign-in.md`.
- **Delete this account** removes the workspace, every row belonging to it, and the sign-in. All tables cascade from the account row.


#### Supabase Auth setup (dashboard, once per project)

1. **Authentication → Sign In / Providers:** turn on **Allow anonymous sign-ins** (the demo button).
2. **Authentication → URL Configuration:** Site URL `https://clockwork-live.vercel.app`. Redirect URLs `https://clockwork-live.vercel.app/auth/callback` and `http://localhost:3000/auth/callback`.
3. **Authentication → Emails → SMTP Settings:** a custom sender. Supabase's built-in one only delivers to the project's team, two emails an hour. With Gmail: host `smtp.gmail.com`, port `465`, username and sender email both the Gmail address the app password was made for, password the 16-letter app password (needs 2-Step Verification on).
4. **Authentication → Emails → Templates:** paste the files in `docs/emails` over the default ones. Their links go straight to `/auth/callback` and work in any browser; the default link only works in the browser that asked for it.
   - Confirm signup and Magic Link: `sign-in.html`, subject `Your Clockwork sign-in link`
   - Change Email Address: `change-email.html`, subject `Confirm your email for Clockwork`

### Turnstile on the intake form (optional)

Without this, the form still has its limits and spam triage, but does not ask for proof of a person.

1. In the Cloudflare dashboard, **Turnstile → Add widget**. The free plan needs no card. Add the web app's hostname (and `localhost` to use it locally), mode **Managed**.
2. On the API, set `TURNSTILE_SITE_KEY` and `TURNSTILE_SECRET_KEY`. The web app needs nothing: the form asks the API for the site key.

To try it without a widget, use Cloudflare's [test keys](https://developers.cloudflare.com/turnstile/troubleshooting/testing/), which work on localhost.

### Sending from Gmail (optional)

Without this, approving a message only records it, and no replies are read.

1. In the [Google Cloud console](https://console.cloud.google.com/), make a project and enable the **Gmail API**. No billing account is needed.
2. Choose who can connect. **Personal**, for only the account you are signed in with, is set up on [its own page](https://console.cloud.google.com/auth/overview/personal), which makes the project and the client of step 4 together; it cannot be changed later. **External** in testing (**Google Auth Platform → Audience**) takes up to 100 listed accounts, which reconnect every 7 days.
3. **Data Access:** add the scopes `gmail.compose` and `gmail.readonly`.
4. **Clients:** create a **Web application** client. Redirect URIs, exactly: `http://localhost:3000/auth/gmail/callback` and `https://<your web app>/auth/gmail/callback`.
5. On the API, set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `WEB_URL` and `TOKEN_KEY` (`.env.example` says how to make one). Use a different `TOKEN_KEY` for each deployment.
6. Sign in to the app and use **Settings → Connect Gmail**. Then check that Gmail behaves as the code expects; this sends you two short emails:

```bash
cd apps/agent && PYTHONPATH=src python scripts/check_gmail.py --account <id>
```

### Errors in Sentry (optional)

Without this, errors are only in the host's log.

1. Make a free account at [sentry.io](https://sentry.io) (the Developer plan: one user, 5,000 errors a month) and two projects in it, one for Python and one for Next.js.
2. On the API, set `SENTRY_DSN` to the Python project's DSN. On the web app, set `NEXT_PUBLIC_SENTRY_DSN` to the other's and redeploy, since it is read at build time.

An event carries the exception types, the stack and the request, run and job ids, and never an exception's message (in the web app, only the browser's own `TypeError` and the like keep theirs). For the words, look up the id: `job.last_error` for a job that gave up, the host's log otherwise (`docs/adr/0017-logs-errors-and-the-ops-page.md`).

### The ops page (optional)

Queue, model and approval numbers across every workspace, at `/activity/operations`. Set `OWNER_USER_ID` on the API to your own workspace's id (`select id from account`, or the account id in your intake link). Only that sign-in gets the page and its link; anyone else gets a 404.

### Demo data

```bash
cd apps/agent && PYTHONPATH=src python scripts/seed_demo.py --account <id>
```

Fills a signed-in workspace with the same rows as **Try the demo**, without calling the job feeds or a model. It writes no agent runs, events or approvals.

## Tests

```bash
cd apps/agent && PYTHONPATH=src python -m unittest discover -s tests -t .
```

No network or database needed. The tests in `tests/integration` are skipped unless asked for; they run the API against the local stack and only ever connect to localhost:

```bash
docker compose run --rm migrate
docker compose stop worker   # it would run the tests' jobs for real; the tests refuse to start while it listens
cd apps/agent && DB_TESTS=1 PYTHONPATH=src python -m unittest discover -s tests -t .
```

CI runs both, plus `ruff`, `mypy` and the web typecheck, lint, tests (`npm test`: whose token a tab uses) and build.

`TEST_DATABASE` names another database on the same server, so parts of the suite can run side by side. Each needs its own, made with `infra/init-roles.sql` and then `scripts/migrate.py`.

 The tests cover:
- approving, rejecting and paying: what each writes, that a failure part way writes nothing, and that simultaneous clicks act once
- the hold on a yes: undoing it, and an undo and the worker meeting at the same moment
- one workspace being unable to read or write another, through any route and, with row level security, through SQL that leaves out its `where`
- what the dashboard and list routes return, and all table access staying in `repo/`
- quote arithmetic, invoice numbering and payment-terms parsing
- link classification, including not marking "applications close on 30 September" as closed
- evidence verification and score caps
- greetings
- rate-limit and transient-error retry detection
- the model gateway: what each provider's refusal means, which one is asked next, and the pre-filter before scoring
- cleaning ids the model copies back with look-alike dashes
- page-window arithmetic
- what an address somebody else gave may reach, and input no form of ours would send
- sending from Gmail: one email however the worker dies, the daily cap, opting out, connecting and disconnecting
- reading replies: each stored once, other mail left unopened, and emails that give the agent orders getting nothing done
- the intake form: the limits, Turnstile, and spam costing at most one model call
- the eval harness itself, with a scripted model in place of a real one
- live updates: what the database sends, to whom, and who may join the channel

## Evals

Whether the agent does the right thing, not whether the code works: 23 situations in `evals/scenarios.py` (a client replied or went quiet, asks for a quote, spam, attempts to give the agent orders, an overdue invoice), each with what should be left behind. Each is set off the way production does it and graded on the database afterwards.

```bash
docker compose run --rm migrate
docker compose stop worker
cd apps/agent && PYTHONPATH=src python -m evals.run            # --model <id>, --only <word>
```

It asks the real free models and spends about 80 requests of the day's allowance. Run it after changing a prompt, a tool's description or a model. On GitHub: Actions → evals → Run workflow, with `GROQ_API_KEY`, `GEMINI_API_KEY` and `OPENROUTER_API_KEY` as repository secrets.

## Load tests

`compose.load.yaml` is a stack of its own: its own database, one processor each for the API and the worker, and `scripts/load/fake.py` in place of every model provider and of Supabase sign-in. It reads no `.env`, so no real key is in it. k6 runs from its Docker image.

```bash
python apps/agent/scripts/load/run.py jobs --messages 240 --lanes 8    # how fast the queue drains
python apps/agent/scripts/load/run.py reads --rates 10,20,40,80        # page reads a second
```

Each run starts from an empty database. Results and what limits them: `docs/perf/load.md` and `docs/capacity.md`.

## Page speed

```bash
python apps/agent/scripts/load/pages.py            # --runs 3 --only <path>
```

A production build of the web app over the load stack, signed in with a fake token on the demo's rows, so no account or model is touched. For each page: the server's time to the first byte and to the whole document, then Lighthouse 12 with its mobile throttling. Needs Chrome and `npx lighthouse@12` once, and ports 3000, 8000 and 9000 free. Results: `docs/perf/pages.md`.

## Live updates

The database says when an approval or a run is made or changes status, on the workspace's private Supabase Realtime channel, and the page reads it through the API (`lib/live.ts`, `db/027`, `docs/adr/0020-live-updates.md`). Only the Today, Approvals and Activity screens open that connection. Without it the pages poll: the frame asks for `/summary`, and Today and Approvals read their lists again only when that comes back different (`components/live-refresh.tsx`). With a local database and the hosted sign-in the connection is made but nothing is sent, so a change takes up to a minute to show. A local database made before `027` lacks the stand-in for Realtime in `infra/init-roles.sql`; it needs that applied for the tests of this.

## Deploying to Vercel

Two Vercel projects from this repository. Each needs the other's URL, so order matters.

Apply pending migrations (`python scripts/migrate.py`) before deploying code that uses them.

The API's database blocks run as the `clockwork_user` role that `015_row_level_security.sql` creates, so that migration must be applied before the code that uses it. Code that opens a database block needs a scope: `db.as_user(user_id)` for one workspace, which row level security confines, or `db.as_service()` for the few places that span workspaces or belong to none, such as the job queue's lease and the model allowances. `AS_SERVICE` in `tests/test_data_access.py` lists them, and a new one fails that test until it is added (docs/adr/0007-row-level-security.md). A block with neither raises `NoScope`.

1. **Agent API.** New Project → import the repo → Root Directory `apps/agent`. Vercel detects FastAPI and loads `app.py`. Set `DATABASE_URL` (the **transaction** pooler string, port 6543), `SUPABASE_URL` and `GROQ_API_KEY` (plus `GEMINI_API_KEY` and `OPENROUTER_API_KEY` for fallback), deploy, and copy the URL.
2. **Web app.** New Project → same repo → Root Directory `apps/web`. Set `NEXT_PUBLIC_API_URL` to the API's URL, plus `SUPABASE_URL` and `SUPABASE_ANON_KEY`, and deploy. The build fails if it is missing or points at localhost.
3. **Connect them.** In the API project, set `ALLOWED_ORIGINS` to the web app's URL and redeploy. Until then, browsers block the site's API calls.
4. **The worker.** Vercel has no always-on process for `python -m clockwork.worker`, so the database wakes the API instead.
   - Set `CRON_SECRET` (a long random string) on the API project.
   - In Supabase, store the drain URL and the secret in Vault and schedule the drain with pg_cron and pg_net: [`infra/supabase/worker-cron.sql`](../infra/supabase/worker-cron.sql) has the steps. Every minute it turns due tasks into jobs and, only if there is work, calls `POST /internal/worker/drain`, which runs jobs until its 240-second budget would not fit the next one.
   - As a backup, add repository secrets `AGENT_API_URL` and `CRON_SECRET` on GitHub; [`agent-tick.yml`](../.github/workflows/agent-tick.yml) calls the same endpoint now and then.
   - The **Jump ahead** buttons in the app run due tasks immediately either way.

## Implementation notes

**Logs.** One JSON object a line, with `request_id`, `run_id` and `job_id` when there are any (`logs.py`). Pass values as arguments (`logger.info("... %s", x)`) or in `extra`, never in an f-string: the message as written is what an error report sends.

**Database access.** The api talks to Postgres directly, through a pool. All SQL is in `repo/`, whose functions take a connection and a required `user_id`; `tests/test_data_access.py` fails on a query sent from anywhere else. Writes that belong together go through `db.transaction()`. Never call a model inside a transaction.

**Rejecting a card.** Rejecting a quote or invoice card also voids its draft, so the deal can be quoted, or the quote invoiced, again. A voided invoice's number is not reused.

**Approving.** A yes is held for 10 seconds (`decisions.py`, `docs/adr/0021-hold-before-sending.md`): the card is `held` and a `carry_out` job is queued, and nothing else has changed, so undo only puts the card back. When the job runs, everything the approval changes is one transaction, including a letter in the `outbox` and the job that delivers it. If it fails, nothing was written and the card waits again with the reason on it. The approval is `approved` until the letter is delivered, then `executed`, or `failed` if delivery gives up; its job can then be retried from Activity. Only `executor.py` adds letters. To change what happens on a yes, change the executor, never the approve route.

**Sending.** `letters.route` decides how a message goes, for the card and for the approval alike, and carrying the approval out fixes it on the letter: `gmail`, or `stub`, which only records it. `delivery.py` saves a Gmail draft, records its id and sends that draft, so an attempt after a crash can tell whether it went (`docs/adr/0014-gmail-send.md`). Only `gmail.py` talks to Google. Raise `retry.TryLater` for trouble that passes; with `free=True` the wait costs the job no attempt. In tests, `tests/fake_gmail.py` stands in for Google and can end the worker before or after any call.

**Receiving.** `inbox.py` is the `check_mail` job: every 5 minutes for each connected mailbox (`mail_check_due` in `db/023`), it reads Gmail's history from a stored cursor, keeps the answers to letters sent from that account, and queues the agent. The hosted cron needs no change, since `job_work_waiting` counts a due mailbox. To try the runs against injected instructions: `python scripts/measure_inbox.py`, with `--real` for the free models (`docs/adr/0015-gmail-receive.md`).

**The intake form.** The route only admits and saves (`intake.admit`: size, sender limit, Turnstile, workspace limit). The `intake_message` job sorts the message (`intake.judge`) and runs the agent on what is not spam, as work nobody is waiting for. The limits are `llm_budget` rows named `intake/...`. To measure: `python scripts/measure_intake.py`, with `--real` for the free models (`docs/adr/0016-intake-protection.md`).

**A client's words.** Whatever reads a client's email or form message calls `context.note_email()`, as `threads.messages` does; from then on the router only asks providers in `MAY_READ_EMAIL`. A new way to read a received message, or anything written from one, has to note it too.

**Runs a client set off.** Queue them with `runs.queue_conversation_run`, which limits the run to that thread and the tools in `tools/conversation.py`. A new tool is not given to them unless it is added there; before adding one, ask what an email could make it do, and add a case to `tests/injection_cases.py`.

**Repeating a write.** Routes that take `once` are one transaction and accept an `Idempotency-Key` header: the same request with the same key gets the first answer again. The web client sends a key with those and retries them. A route that calls a model or the network must not take one until it queues a job instead (`docs/adr/0009-idempotent-writes.md`).

**Work behind a 202.** The route opens a run and queues a job naming it (`runs.queue_run`); the screen follows the run with `followRun` until it ends. Every attempt of the job writes to that run, and the worker closes both together. To add one: a handler in `requested.py` that returns `{"outcome": ...}` and is safe to run twice, and a `Kind` in `worker.py`.

**Link checking.** Checks run in this order:
1. the host answers
2. the status isn't 404 or 410
3. the page didn't redirect to the site root
4. the page doesn't say the role is closed

A 403 or 429 is recorded as "couldn't check", not "gone". Hacker News postings are checked through its item API, which exposes `deleted` and `dead` flags. Scraping its web pages got 429 on 19 of 28 checks; the API brought that to 1 and the run from 201s to 41s on an 84-posting workspace.

**Paging.** Opportunities, runs, threads and deals are paged server-side with `?limit=&offset=`. The total is returned in an `X-Total-Count` header. Activity takes the same two and returns its counts in the body. Clients and Money come as one list, up to a limit.

**Payment reminders.** Tone escalates by `invoice.chase_count`, which only increases when a reminder is approved. Marking an invoice paid cancels the pending reminder task, and a reminder approved but not yet delivered is withdrawn. An invoice has at most one reminder waiting or on its way, by a unique index. A scheduled payment check calls `chase_payment_for` directly rather than through the agent.

**Check-ins.** A scheduled follow-up or quote check-in is pushed back 3 days, without a model call, while a drafted reply on that conversation is still waiting for approval. A pitch follow-up for a pitch that was never approved is skipped.

**Model roles.** `models.py` and `llm/` are the only places a model provider is named. Every other call site passes a `Role`.

**Agent runs.** A run's transcript is in `agent_step`, a message a row, and `loop.py` decides what to do next from its end. To read one: `select step, message from agent_step where run_id = '…' order by step`. A new tool is a function that returns a dict, added to `ALL_TOOLS`. If it writes, it calls `save_result` as the last thing in its transaction, and gets a case in `WritingToolTest`; see `docs/adr/0012-agent-loop.md`.

**Model capacity.** What is left of each free allowance is in `llm_budget` and `llm_bucket`, shared by every instance. A call reserves its share first and settles up after (`docs/adr/0011-llm-gateway.md`). To see it: `select * from llm_bucket join llm_budget using (budget)`. `remaining` is as of `refilled_at`. Deleting a budget's row resets it. A new provider or model needs a `Budget` in `models.py`; leave a limit as `None` if it is not published.

**When capacity runs low.** A `Kind` in `worker.py` says whose share of a day it spends (`spends`), and `capacity.KEEP_BACK` how much each share leaves behind. A `ProvidersUnavailable` costs a job no attempt for 48 hours. A stand-in that needs no model is used only when `retry.long_wait` says so, and says in what it writes that no model wrote it. `invoke_model(cache=True)` is for a question that only reads and has a schema (`docs/adr/0013-when-capacity-runs-low.md`).

## Code layout

```
apps/agent/                FastAPI + the agent
  src/clockwork/
    agent.py               run_agent(): a run from trigger to answer, for messages and scheduled tasks
    api.py                 HTTP routes
    audit.py               writes the run trace (agent_event)
    clients.py             where each client stands, in a word
    config.py              settings from the environment
    context.py             the workspace and run a tool is working for
    auth.py                checks supabase access tokens
    logs.py                json lines, and an id for each request
    reporting.py           what an error sends to sentry
    ops.py                 the numbers on the owner's ops page
    delivery.py            delivers an approved letter from the outbox
    demo.py                the demo workspace's rows
    demo_limit.py          what the demos may ask of the models in a day
    clock.py               virtual clock: the time as a workspace sees it
    decisions.py           a yes or a no, the hold, and undoing either
    db.py                  postgres pool and transactions
    gmail.py               google's oauth and the gmail calls
    evidence.py            evidence index, citation checks, score caps
    executor.py            carries out an approval after a human approves
    formatting.py          markdown in a letter, for the email; the web draws it by the same rules
    greeting.py            who a message greets, decided in code
    idempotency.py         Idempotency-Key: one answer per key
    ids.py                 cleans ids the model copies back with look-alike dashes
    inbox.py               reads answers from a connected gmail
    intake.py              what guards the public form: limits, turnstile, spam triage
    importer.py            reads GitHub and a portfolio site into the profile
    ledger.py              model calls, token costs, daily spend cap
    letters.py             how an approved message goes out, and the email itself
    llm/                   the model gateway: capacity, http client, router
    loop.py                the agent loop: ask the model, run its tools, until it answers
    mail_text.py           what a received email says, without the quoted letter
    mailbox.py             connects a gmail account and keeps its token encrypted
    models.py              model per role, and pricing
    overview.py            the numbers behind the frame's counts
    payments.py            recording that a client paid, and undoing it
    prefilter.py           which postings are worth a model call
    repo/                  all the SQL; user_id required
    requested.py           jobs a button queues
    retry.py               rate-limit retries
    runs.py                records button-started work as runs
    scheduler.py           what a due task does when its job runs
    schemas.py             the shapes a model's structured answers must fit
    search.py              one search across clients, quotes and runs
    today.py               what needs you, and what comes next
    steps.py               the run's saved transcript, and a tool's answer with its writes
    sources/               one adapter per job feed, plus link checking
    tools/                 the 12 agent tools
    web.py                 reads pages at addresses others gave, on the public internet only
    worker.py              the job queue's worker: leases, retries, dead letter
  db/                      SQL migrations, applied in order
  scripts/                 migrations, demo data, measurements
  evals/                   situations run against the real models, and their grading
  tests/                   unit tests; integration/ needs the local stack

apps/web/                  Next.js 16 (App Router)
  src/app/
    welcome/               the front page, shown at / to a signed-out visitor (docs/adr/0024)
    privacy/, terms/       open to everyone; who runs the site is in lib/operator.ts
    onboarding/            setup: profile, read work, find, check, score
    today/                 what needs you and what comes next; [id] is one letter
    leads/                 leads ranked by fit, with evidence; [id] is one lead
    approvals/             letters waiting, going out and decided; [id] is one letter
    clients/               who you are talking to; [id] has the conversation, quotes and invoices
    money/                 quotes and invoices; [id] is one of them
    activity/              what the agent did, and jobs that gave up; [id] is one run, live
      operations/          the owner's ops page
    settings/              profile, spend cap, intake link, gmail, opt-outs, account
    signin/                magic link and the demo
    auth/                  magic-link and gmail callbacks, access token for the browser
    intake/[account]/      public intake form
    stop/                  public opt-out page, linked from every email
  src/components/          shell/ is the frame, letter/ an approval, client/, front/, door/
  src/lib/                 the api client, sign-in, live updates, wording
  src/proxy.ts             reads the session on every request, and guards the pages
```
