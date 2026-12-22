# the one page anyone can post to

## problem
the intake form is the only page a stranger sees, and it was the cheapest way to hurt the app. a post saved a conversation, made a deal and queued the agent, with no sign-in and no limit. the agent runs on free models that allow about a hundred requests a day each, shared by every workspace. a short script could spend the lot.

## measurement
a hundred messages from one address: all accepted, a hundred jobs queued. a million character message: saved whole. an advertisement for seo: five model requests, a deal in the pipeline, and a polite reply to the advertiser waiting for approval.

## options
- a captcha alone. it stops most programs and does nothing about a person pasting adverts, or about one that gets through.
- rate limits in memory. on serverless each instance counts its own.
- a model deciding what is spam. it is the thing being protected from the flood.

## decision
layers, cheapest first. size, then a limit per sender, then cloudflare turnstile, then a limit per workspace. the order is the point: a flood from one address is refused before it can use up the workspace's share, so real enquiries still get in. the limits reuse the postgres token buckets that already count the model allowances. behind the form, rules in code, then one small model call, and only then the agent. (docs/adr/0016-intake-protection.md)

spam is kept, not thrown away: a sorter that is wrong about one real enquiry should cost a click, not a client.

the form's messages also stopped going to gemini. client email already did not, and a stranger's name and words typed into a box are no less theirs.

## result
- 100 of 100 accepted became 3 of 100.
- the advertisement went from 5 model requests and a drafted reply to 1 request and nothing drafted.
- the sender sees the same "received" page whatever was decided.

## lesson
the protection that matters most cost no model and no third party: counting. and the first thing to decide about a filter is what happens to what it gets wrong.
