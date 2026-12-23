# the fix that made the pages slower

## problem
the app's pages had not been measured since the first baseline. it showed an intro of four seconds before the first form, and two left-open approvals tabs would have used up the month's free function calls.

## measurement
lighthouse on a production build, ten pages, against a local api and database with a fake sign-in. every page's largest paint was 2.7 to 3.0 s. the server sent a whole document in under 60 ms, so the time was not being spent there. the first form had no largest paint at all: it faded in from invisible behind the intro.

## options
- live updates: subscribe to table changes, or have the database send a message saying something changed.
- the intro: remove it, or make it short and draw it over an already painted page.

## decision
- the database sends "this table changed" on a private channel per workspace, and the page reads through the api as before. subscribing to the tables would have needed read access that the data api would share. (`docs/adr/0020-live-updates.md`)
- intro cut to 0.6 s, first visit only, in css.
- lists in the profile's pickers built when opened.

## result
- the first measurement after the changes was about 0.5 s **slower** to its largest paint. the library for the live connection loaded as a page mounted, so it was moved to after load. pages still read 0.3 s slower.
- the laptop swings that much, so the old and new builds were then measured in turns, on three pages: the gap held.
- part of the gap was the test itself: the test stack had no realtime server, so what was measured was a connection failing and retrying.
- with a working connection it still cost up to 0.25 s and 16 kB on every page, for a sidebar count. now only approvals and runs connect.
- final: settings blocks the main thread for half as long (1586 → 847 ms), the first form went from 4 s to painted at once, one approvals tab makes 86,000 calls a month instead of 605,000. most pages' paint times did not move.

two more things turned up by using it. a new card appeared under a heading still saying "nothing waiting on you", which the old polling had done all along. and the background blur, the obvious suspect for slow paint, was not it.

## lesson
measure in turns, not one after the other. and check what the test stack is really doing: a missing server looked like a slow library.
