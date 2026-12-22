# sending a write twice, and doing it once

## problem
the web client retried reads and refused to retry writes. if the answer to "approve" got lost, the person saw an error for something that had happened, and pressing again said "approval is executed, not pending". "chase now" kept a request open while a model wrote the reminder. and real email is coming, which cannot be part of a database transaction, while approving treated deciding and sending as one step.

## measurement
the plan was to turn approve into a background job, because it was on the list of slow routes. timing it first showed there is no slow part: 18 to 22 round trips, no model, about 40 ms locally. more than half of it was bookkeeping, a run record written in separate transactions around the real one. chase is different: 14 seconds on a cold worker.

## options
- approve as a job, or approve in the request with only the delivery as a job.
- idempotency keys with an "in progress" state and a timeout, or keys claimed inside the same transaction as the work.
- answer a duplicate that arrives mid-flight with 409, or let it wait.
- the job row as the outbox, or a letter of its own.

## decision
approve stays in the request, as one transaction that also writes a letter and queues its delivery. chase answers 202 and the screen follows its run. a key is a row inserted in the transaction that does the work, with the answer saved beside it, so the primary key does the waiting. (docs/adr/0009-idempotent-writes.md)

## result
- approve is 12 to 16 round trips with the key included, down from 18 to 22. a failure still arrives while the card is on the screen, and still means nothing happened.
- in a real browser, with the first response thrown away after the server had done the work: the client sent the same key again, got the saved answer in 22 ms, and there was one message.
- six requests at once with one key: one does the work, five replay it. if the first one fails while a duplicate waits, the duplicate does the work.
- approving and sending being two steps opened a gap that was not there before: a client could pay between them and still be reminded. delivery now looks at the invoice again and takes the reminder back.
- an old race is closed too. "chase now" and a scheduled check could each draft a reminder; a unique index allows one.
- all the tests passed the first time, so eight guards were broken on purpose to see whether they would notice. two were not noticed. one test never hit its race, and one did not look at the run in the moment that mattered. both were fixed and then failed as they should.
- a test of the new worker lane failed by 0.35 s once: docker's clock and the laptop's disagreed, and the worker was subtracting one from the other. postgres does that subtraction now.

## lesson
measure before moving work to the background. the slow route had nothing slow in it, and a job would have made it slower and its errors later. and when the work is one transaction, put the idempotency key inside it: the state most designs spend their effort on, "started, not known to have finished", then does not exist.
