# adr-0004: test a pooled connection only after it has sat idle

status: accepted · date: 2026-12-21

## context
a serverless instance is frozen between requests and may wake holding a socket the other end closed, so the pool tested every connection before handing it out. the test is a round trip. a request takes a connection at least twice (the auth check, then the route), so once reads moved off the rest client the simple routes went from 2 round trips to 4.

## decision
test a connection only if it was last used more than 5 seconds ago, or the last block that used it raised. wall clock, not monotonic: a monotonic clock need not advance while an instance is frozen.

## rejected alternatives
- test on every checkout: doubles the round trips of the common routes to guard against a case that needs an idle gap.
- never test, retry on failure: a retry is only safe if nothing was written, and `connection()` cannot know that.
- one connection for the whole request: it would stay taken through model calls, which run for seconds.

## consequences
- a warm request pays no test. the first one after a quiet spell pays one round trip, as before.
- a connection that dies within 5 seconds of being used fails one request. it is then discarded, and the next request gets a new one.
- revisit if the api moves to a long-running host next to the database, where the round trip costs almost nothing.
