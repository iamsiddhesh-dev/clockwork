# moving eight slow clicks out of the request

## problem
eight clicks still made the browser wait for a model, a job board or somebody else's web server: fetch, check links, score, pitch, quote, read my work, log a reply, and the public intake form. a stranger filling that form in watched a spinner for ten seconds while a model read their message. a dropped connection lost the answer, and there was nothing to see in between.

## measurement
timed on the old code with real models: 1.5 s for a pitch, 10 s for the intake form, 20 s to check 40 links, 18 s to score 10 (41 s another time the same day). up to 85 database round trips in one request.

## options
- scoring: one job per batch run in parallel, or one job that works through the batches and can resume.
- where a finished job leaves what the screen needs: a new column, a new table, or the last step of the run it already writes.
- `/kickoff`, which nothing called: move it to a job, or delete it.

## decision
the same three pieces that "chase now" used: the route queues a job and answers 202 with a run id, the worker does the work, the screen follows the run. scoring is one job that saves each batch, because it already pauses between batches for the free tier's limit and parallel jobs would only queue up behind that limit. results go on the run's last step. kickoff is deleted. (docs/adr/0010-async-routes.md)

## result
- every one of the eight answers in 20 to 40 ms. the work takes as long as it did, but now it has a progress line, an outcome and a failure that says so.
- "scored 5 of 10" appears while the second batch is still out, and the list fills in underneath.
- the harder part was that a job can be run twice. each of the three that drafts something now looks for its own draft first, and again under a lock just before writing.
- the obvious lock was wrong. `for update` on the workspace row deadlocked two clicks against each other: saving an idempotency key takes a weak lock on the same row, so each click held one and waited for the other. `for no key update` does not collide with it.
- the test for that lock passed with the lock removed. the two clicks never overlapped closely enough to matter. it now holds each one at the dangerous moment, and fails with the wrong lock and with none.
- eight guards were broken on purpose to check that a test notices each. they all do, including the one above after its fix.

## lesson
answering quickly is the easy half. once work is a job it will sooner or later run twice, so the question for each one is what the second run finds. and a test of a race proves nothing until it has been seen to fail.
