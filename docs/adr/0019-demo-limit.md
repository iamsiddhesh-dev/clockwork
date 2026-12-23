# adr-0019: a limit on what the public demo asks of the models

status: accepted · date: 2026-12-23

## context
the free models allow about 200 requests a day and a client's reply takes about six (`docs/capacity.md`). anyone can start an anonymous demo, and it drew on that allowance with no limit of its own. one route, `POST /runs`, ran any prompt a signed-in caller sent, and nothing in the web app called it.

## decision
- `POST /runs` is removed.
- a demo workspace may make 18 model requests a day and all demo workspaces together 60, refilling through the day. numbers chosen with the owner: about three replies a visitor and ten in all, leaving at least 140 requests.
- counted where a model is called (`ledger.invoke_model` and the agent loop). a call no model answered is given back. routes that lead to a model also answer 429 up front.
- a workspace is marked `anonymous` from the token on each visit, because a job has no token. adding an email ends the demo and the limit.
- workspaces signed in by email have no limit of their own.

## rejected alternatives
- a limit on the routes alone: misses check-ins that come due, the demo's fast-forward, retries and messages from a demo's public form.
- a limit per workspace alone: passed by starting another demo.
- a limit per address: the visitor's address is not known in a job, and shared addresses would share it.
- a captcha on starting the demo: slows one person little and costs every visitor a step.
- counting tokens as well: requests run out first.

## consequences
- a busy day can spend the demo's share, and later visitors can look around but not run the agent until some refills.
- one more read per model call, to ask whether the workspace is a demo.
- the limit is on calls made, not on what the provider counts: a call it counts and then fails is given back here.
- revisit when strangers can sign up by email (a custom sender in supabase): they would then need a limit too.
- migration `026` must be applied before this code is deployed: every signed-in request writes the new column.
