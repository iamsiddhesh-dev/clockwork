# when the free models run out, what gives way

## problem
everything here runs on free allowances, some as small as a hundred requests a day. the gateway already knew what was left and how long until there was more. the job queue did not care: a job that found no model used up one of its five attempts, the same as a job that crashed. and a request was a request, whether a person was waiting on it or it was the thirtieth posting in a bulk score.

## measurement
real jobs against a fake provider that refuses for an hour. a payment reminder, a scoring run, a client's message and a pitch went in. three of the four died. the fourth was the scoring run, which ended as "succeeded: scored 0, 10 failed". when the allowance came back, nothing happened, because there was nothing left to run.

then six requests left in the day, with a scoring run ahead of a reminder and a pitch. scoring took all six.

## options
- more attempts, longer backoff.
- fixed slices of the day for each kind of work.
- a floor each kind of work must leave, and waits that cost nothing.

## decision
the floor, and free waits. a scoring run leaves 30% of a day for others, a scheduled check-in 10%, and a person's click may take the last one. a job waiting for a model keeps its attempts and says in its trace how long it expects to wait. where code can give an honest answer it does: a stock reminder, or a keyword score that says it is not an ai score. a reply or a price just waits. (docs/adr/0013-when-capacity-runs-low.md)

## result
- the same hour: no dead jobs. the reminder was drafted and the postings ranked during the outage, and the rest finished when it ended.
- the same six requests: the reminder and the pitch got theirs, and scoring waited.
- the same extraction twice: one request instead of two.
- 19 guards were broken on purpose and 1 went unnoticed: nothing checked that a scheduled check-in held anything back.

## lesson
"retry it" treats a full queue at a provider like a bug in the code. they need opposite things: a bug should run out of tries, a wait should not. and the fallback that is easy to write is not always one you should: a template can chase an invoice, but it should not answer a client.
