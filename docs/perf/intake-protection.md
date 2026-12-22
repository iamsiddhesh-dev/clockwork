# what a stranger can make the intake form cost

measured 2026-12-22 on the local stack with `apps/agent/scripts/measure_intake.py` (`--real` for the free models). before and after are the same script.

## a burst and a very large message

| | before | after |
|---|---|---|
| 100 messages from one address | 100 accepted | 3 accepted, 97 answered 429 |
| conversations and jobs saved | 100 and 100 | 3 and 3 |
| a 1,000,000 character message | 202, all of it saved | 413, nothing saved |

## what one message costs

| | before | after |
|---|---|---|
| an advertisement: model requests | 5 | 1 |
| tokens | 5,674 | 343 |
| drafts left for approval | 1 (a polite reply to the advertiser) | 0 |
| deals added to the pipeline | 1 | 0 |
| time to finish | 27.3 s | 1.7 s |
| a genuine enquiry: model requests | 6 | 6 |
| tokens | 6,607 | 5,113 |

- before, both went partly to gemini's free tier. after, neither does: groq only.
- the enquiry costs the same number of requests although it is now sorted first. what the agent does between runs varies (4 to 5 replies of its own), so one run each does not show a difference of one. sorting adds one request to every enquiry.
- one advertisement and one enquiry are not an accuracy figure. how often the sorter is wrong has not been measured.

## not measured
- the added time on the hosted app: two statements for the limits, and one call to cloudflare.
- the limits (3 a minute and 10 a day per sender, 10 and 40 per workspace) are choices, not derived from traffic.
