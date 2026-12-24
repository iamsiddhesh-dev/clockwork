# adr-0015: reading a client's answer from gmail

status: accepted · date: 2026-12-22

## context
letters go out from the freelancer's gmail (adr-0014), and the answers land in the same inbox. the freelancer had to paste each one into the conversation. reading them adds two problems the pasted box never had. the mail is google user data, which google forbids using to train a general model, and gemini's free tier uses what it is sent to improve google's models. and a stranger can now set off an agent run just by writing an email.

## decision
- **poll gmail's history** every 5 minutes, one `check_mail` job per connected mailbox, from a stored cursor. the cron that already asks the database whether there is work treats a due mailbox as work. "check for replies" in settings asks at once.
- **only answers to our own letters.** a message is matched by its gmail thread, or by the message-id it says it replies to. headers are read first; a body is asked for only once a message has matched.
- **each gmail message is stored once** (unique on its id), in the transaction that queues the run. the cursor moves only past what is dealt with. a cursor gmail no longer keeps means reading the threads letters went out on.
- **client email goes only to models that don't train on it:** groq, then openrouter asked for hosts that keep no data. it holds from the moment a run reads such mail, including what was learnt from it (a deal's summary), and is saved with the run for whoever carries it on. the router enforces it at each call, by a list of providers allowed, so a new provider is excluded until its terms are read. widened on 2026-12-24 to everything a client writes, a reply pasted in by hand too: before, one on a conversation that began with a pitch was not covered.
- **a run set off by a client's words gets five tools, on that conversation only:** read the thread, extract requirements, qualify, draft a reply, draft a quote. this covers intake messages, pasted replies, emails and follow-ups on a conversation. the limit is in code: a tool not given does not exist for the run, and an id from elsewhere is refused.
- **the approval gate is unchanged.** a draft goes to the thread's contact, not to whoever wrote.

## rejected alternatives
- **gmail push through pub/sub.** replies would arrive in seconds. it needs a google cloud topic and subscription, a public endpoint that verifies them, and a watch renewed weekly, and may need billing. a freelancer does not need a reply drafted within seconds.
- **every free model, as for other work.** more capacity and no code. against google's policy and gemini's own terms, which say not to send personal information to the unpaid tier.
- **no model on received mail.** safest, and it gives up the draft, which is the point.
- **telling the model to ignore instructions in emails.** the prompt does say it, and it is not the guard. a real `gpt-oss-120b` still tried to open another conversation when an email asked (`docs/perf/gmail-receive.md`).
- **a second model that screens each email for injection.** another call per email from the same small allowance, and it can be talked round too.
- **searching the inbox for each client's address.** asks gmail about mail that has nothing to do with us, and misses a colleague who answers.

## consequences
- a reply is seen up to 5 minutes late, about a minute more on the hosted app.
- without gemini a reply draws on groq's 200 requests a day, about 30 replies, and waits when they are used. openrouter's free model is the third choice and was refusing calls as overloaded every time it was tried on 2026-12-22.
- a conversation that holds one email stays on those models for good.
- a follow-up on a conversation can no longer raise an invoice or schedule work by itself.
- not read: mail in spam, automatic replies and bounces, answers to letters the freelancer sent by hand, and what the freelancer types back in gmail themselves.
- a reply with a new subject is found by regular checks, not when rereading threads after a lost cursor.
- received emails stay on their conversations after gmail is disconnected, until the workspace is deleted.
- google asks apps using these permissions for a protection against prompt injection; the tool limit and the approval gate are ours.
