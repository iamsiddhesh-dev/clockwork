# what broke, without what it was holding

## problem
the app had a queue, a model gateway and a send path, and no way to see any of them. a failure was a line of text on a server nobody was looking at.

## measurement
one message in and one job dying wrote 9 lines. none was structured, none named the run or the request, and nothing connected the click to the job it started. on the hosted api the info lines were not written at all.

## options
- turn on sentry with its defaults. quickest, and it sends exception messages. here those quote clients: a model's refusal repeats the prompt, postgres quotes the row.
- scrub the messages with patterns. catches email addresses, misses a name or a sentence.
- send nothing but what is on a list.

## decision
json lines with a request, run and job id, the request id carried into the job. sentry gets an event rebuilt from a list: the types, the stack, the message as written in the code, the ids. the client's words stay at home. an ops page from sql, for one owner, with numbers and ids and never text. (docs/adr/0017-logs-errors-and-the-ops-page.md)

## result
- one id finds the request, the job it queued and why that job failed.
- a job that gave up, a browser error and a server render error each reach the error tracker, with no client text in them.
- the error tracker's sdk is not downloaded until something breaks.

two things the tests and the click-through caught. the new major version of the python sdk no longer reports logged errors unless told to, so the first setup would have reported nothing and looked fine. and the free host keeps logs for about an hour, so "the words are in our logs" is only true for that long; a failed job keeps them in its own row.

## lesson
an error tracker is one more place your users' data goes. decide what it gets by listing what may leave, not what may not. and test that something arrives: silence looks the same as health.
