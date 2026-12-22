# adr-0016: what stands between the public form and the agent

status: accepted · date: 2026-12-22

## context
`/intake/{id}` takes a post from anyone. Before this, 100 of 100 messages from one address were accepted and queued, a 1,000,000 character message was saved whole, and an advertisement cost 5 model requests and left a drafted reply to the advertiser for approval (`docs/perf/intake-protection.md`). The models are free tiers counting about a hundred requests a day each, shared by every workspace.

## decision
- **In the request**, before anything is saved: a body of at most 32 kB, a limit per sender (3 a minute, 10 a day), Cloudflare Turnstile, then a limit per workspace (10 a minute, 40 a day). The order matters: a flood from one address, or one that fails Turnstile, never uses up the workspace's allowance.
- The limits are token buckets in postgres, the same functions that count the models' allowances (`llm_reserve`, adr-0011), under names starting `intake/`. A sender is a keyed hash of the address (an IPv6 /64 is one sender), and a row idle for a day is deleted.
- **In the job**, before the agent: rules that need no model (the honeypot, 5 or more links, link markup, the same words again that day), then one question to a small model. Only what passes becomes a deal and reaches the agent, as work nobody is waiting for.
- A message judged spam is **kept**, marked, with no deal and no draft. The freelancer can say it is not spam. The sender is answered the same either way.
- A stranger's words go only to Groq and OpenRouter, the rule client email already has (adr-0015). Gemini's free tier asks not to be sent personal information.
- If Turnstile cannot be asked, the message is refused and the sender asked to retry. If the model's answer is unusable, the message is treated as a lead. Without keys, Turnstile is off.

## rejected alternatives
- **Limits in memory:** every serverless instance would count its own, and a cold start forgets.
- **Redis (Upstash) for the limits:** a second store and account to do what a row lock already does here.
- **A new table and function for request limits:** the same refill arithmetic twice. The cost of reuse is that the tables' names say `llm_`.
- **Classifying in the request:** the sender would wait for a model, and no route here does.
- **Discarding spam:** a real lead judged wrongly would be gone, with no way to know.
- **Letting messages through while Turnstile is down:** rate limits and triage would still hold, but an outage would switch the check off for exactly as long as it lasts, and the sender who is refused can simply retry.
- **Trusting `X-Forwarded-For` everywhere:** off Vercel it is whatever the sender typed.

## consequences
- Spam costs no model request or one. A genuine enquiry costs one more than before. An answer from the sorter that does not fit its schema is asked for once more, as everywhere.
- Enough senders from enough addresses, each passing Turnstile, can still use up a workspace's 40 a day, and real enquiries are then refused until it refills. The numbers are choices to revisit with real traffic.
- The sorter can be talked round, as any model can. Calling spam a lead gets what every message got before this; calling a lead spam only hurts the sender who did it.
- Turnstile adds a call to Cloudflare inside a request, the one route that waits for someone else's server (up to 5 seconds).
- Behind a shared address (an office, a mobile carrier) people share the sender's limit.
