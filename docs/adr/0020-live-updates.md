# adr-0020: the database says when a screen is out of date

status: accepted · date: 2026-12-23

## context
the approvals page asked for its list every 5 seconds and the app's frame for its counts every 30, in every open tab, visible or not. that is 14 requests a minute for one approvals tab, and two left open passed the 1,000,000 function calls a month the free plan allows (`docs/capacity.md`). the pages send a token to another origin, so the browser also asks permission first (a preflight) and by default keeps the answer for 5 seconds, which adds most of the same again.

the api's row level security runs as a role of our own. `authenticated`, which supabase's data api also runs as, holds no table grant and no policy (adr-0007).

## decision
- triggers on `approval` and `agent_run` send a message on the workspace's private channel of supabase realtime, `user:<id>`, when a row is made or its status changes. it names the table and nothing else (`db/027`).
- one policy on `realtime.messages` lets a signed-in user join their own channel.
- the page reads what changed through the api, as before.
- only the approvals and runs screens open the connection (and later today, the first screen, for the same reason as approvals). while one is up, the sidebar count listens on it too; on other pages the count stays on its 30-second poll.
- polling stays: at the old pace without the connection, every minute with it, never while the tab is hidden.
- the connection is opened two seconds after the page has loaded.
- the preflight answer is kept for two hours.

## rejected alternatives
- realtime's "postgres changes" on the two tables: needs a select policy and grant for `authenticated`, which would open those rows on the data api too, and would send every column to the browser.
- the api holding a stream open (as `/runs/{id}/events` does): a function held open for as long as a tab is, on a plan that bills by it.
- only a longer interval: fewer requests and a slower inbox.
- the connection open on every page: the library is 16 kB more script, and with it two pages' largest paint came up to 0.25 s later (`docs/perf/pages.md`), for a sidebar count that a 30-second poll serves well enough.
- a client of our own over a websocket, to save the 16 kB: a protocol to keep up with, for two screens.
- broadcasting the changed row: it would have to stay right about what a browser may see, and the api already does that.

## consequences
- a card shows in the inbox when it is made, not up to 5 seconds later.
- an idle visible approvals tab makes 2 requests a minute, and a hidden one none.
- on other pages a new card shows in the sidebar within 30 seconds, as before.
- the page's policy is checked when it joins and again with each new token.
- free plan limits, checked 2026-12-23: 200 connections at once, 100 messages a second, 2,000,000 messages a month. a tab is one connection.
- a message that is not sent is a warning in the database's log and the write goes on. the minute's poll covers it.
- supabase makes its messages table's partition for a day once a client has connected. until then a message is dropped with that warning (seen on the hosted project), which costs nothing: nobody is listening.
- with a local database and the hosted sign-in, the connection is joined and nothing is ever sent, so a change takes up to a minute to show.
- migration `027` must be applied for messages to be sent. the app works without it, by polling.
- "allow public access" in realtime's settings can be turned off: this app joins private channels only.
