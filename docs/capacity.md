# how many workspaces the free stack holds

worked out 2026-12-23. **about 7 freelancers using it every day.** what runs out first is the free models' requests, not the app: a day's requests are gone at about 33 client replies, while one worker can draft about 100,000 a day.

## what a piece of work costs

from the eval run of 2026-12-23 on the real free models ([measurements](measurements.md#does-the-agent-do-the-right-thing)). scoring was measured on its own.

| work | model requests | tokens |
|---|---|---|
| a client's reply, read and answered | 6 to 7 | 6,000 to 11,000 |
| a new enquiry from the form, answered | 6 to 7 | 4,500 to 7,500 |
| a spam enquiry | 1 | 300 |
| a check-in that drafts a nudge | 4 | 5,500 |
| a check-in that finds they had answered | 2 | 2,500 |
| a payment reminder | 1 | 800 |
| scoring five job posts | 1 | 3,100 |

## what there is a day

| provider | requests a day | tokens a day | how we know |
|---|---|---|---|
| groq `gpt-oss-120b` | 100 | 200,000 | its reply headers, 2026-12-22 |
| groq `gpt-oss-20b` | 100 | 200,000 | the same |
| openrouter free models | 50, shared by all | | its limits page, 2026-12-23. refused as overloaded whenever it was tried on 2026-12-22 |
| gemini flash-lite | not published | | about 15 a minute seen. may not be sent a client's email |

groq is the only one to plan on: **200 requests a day.** per minute it is 10 requests and 8,000 tokens a model, so about two replies a minute at most.

- client replies: requests run out first. a reply's four agent turns use `gpt-oss-120b`, so about 25 before that model's day is gone and about 33 once the other takes some. by tokens there would be room for about 48.
- gemini takes some of the work that holds no client's email, by an amount nobody states.

## workspaces

one assumed day for a freelancer who uses it: two client replies, one new enquiry and one spam one, two check-ins (one drafts), one payment reminder, ten job posts scored. that is about 29 requests.

200 groq requests ÷ 29 is **about 7 workspaces**. with a quieter day (one reply, one check-in, about 10 requests) it is about 20. scoring stops first: bulk work leaves 30% of each day for people who are waiting (`llm/capacity.py`).

this is arithmetic from an assumed day. change the day and the number changes in proportion.

## the public demo's share

anyone can start the demo, so it is limited: 60 requests a day for all demo workspaces together and 18 for each (`docs/adr/0019-demo-limit.md`). that is about ten replies in all and three a visitor, and it leaves at least 140 requests of groq's 200.

## what breaks, in order

**1. model requests.** at about 33 replies a day. it degrades and does not fail: jobs wait for the allowance to come back, spending no attempt, and the run says so (`docs/adr/0013-when-capacity-runs-low.md`).

**2. vercel's function calls, from tabs left open.** hobby includes 1,000,000 a month. a visible signed-in page asks `/summary` every 30 s. today, approvals and activity hold the live connection, and with it `/summary` is asked every minute; today and approvals read their lists again only when it comes back different. changes arrive on supabase realtime, which makes no function call until there is something to read (`docs/adr/0020-live-updates.md`). a hidden tab asks nothing.

| one tab, left visible around the clock | calls a month | share |
|---|---|---|
| any other page | 86,000 | 9% |
| today, approvals, activity | 43,000 | 4% |

without the live connection a page falls back to 30 s and 5 s, at most 605,000 a month for an approvals tab, all of them `/summary`. over the limit a hobby project waits or is paused.

**realtime's own limits** are far off: 200 tabs at once and 2,000,000 messages a month, one for each new or decided card and run status.

**3. the database, after about a year.** 500 MB. a job added about 15 KB with the load test's short messages; real transcripts are about three times the tokens, so allow 40 KB. at 33 jobs a day that is 12,000 jobs in a year.

**far off: processors.** from the [load test](measurements.md#how-much-it-takes), one api processor serves about 90 page reads a second and one worker processor about 7 jobs a second. vercel includes 4 processor hours a month. at the 9 ms a read measured here that is about 1.6 million reads, past the call limit above.

## what this rests on that was not measured

- vercel's processor speed, and how often it starts a cold function. importing the app took about 2.6 s of processor time in a linux container: at that rate, 480 processor seconds a day is under 200 cold starts.
- egress (5 GB a month on supabase).
- groq's limits page shows these same numbers but calls them base limits of its paid developer plan. the headers on this free account are what the table trusts.

## free terms used here

checked 2026-12-23: [supabase realtime](https://supabase.com/docs/guides/realtime/limits), [vercel hobby](https://vercel.com/docs/plans/hobby) (4 cpu hours, 360 GB-hours of memory, 1,000,000 calls, 300 s a call), [supabase free](https://supabase.com/pricing) (500 MB, 5 GB egress, paused after a week unused), [groq](https://console.groq.com/docs/rate-limits), [openrouter](https://openrouter.ai/docs/api-reference/limits).

## what would raise it

fewer requests a reply: each one also spends a request scoring the lead again. the other lever costs money, so it is outside this project's rule: 10 credits on openrouter raise its free models from 50 requests a day to 1,000.
