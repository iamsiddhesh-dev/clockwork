# picking up where a dead worker stopped

## problem
an agent run is a conversation with a model: it reads the thread, scores the lead, drafts a reply. that conversation lived in the memory of the worker running it. if the worker died, the queue gave the job to another one, which started from the first line. it paid for every reply again, and nothing said the model would choose the same way twice. some tools had a guard against repeating themselves, each its own kind, and the rest trusted the crash to land somewhere else.

## measurement
a fake provider, a real job, and a worker process killed at each of a run's seven model calls in turn. dying at the last call cost six extra requests. the seven runs together cost 26, on a free tier that allows 100 a day. none of them left a second draft: that tool had a guard.

one more case killed nobody. the model that writes the draft was out of allowance, once. the run ended as "completed: i could not draft a reply", and the job as succeeded. nothing would ever have tried it again. the framework had caught the error inside the tool and told the model, and the model had politely given up.

## options
- keep the framework and save its messages from hooks.
- replay from the start, and teach every tool to recognise its own earlier work.
- write the loop, and save the transcript as part of the work.

## decision
write the loop. the hard part was never the loop, it is a crash between a tool's write and the note that says it was done. so there is no between: the tool's answer is saved in the same transaction as its write. and there is no resume code. the loop looks at the end of the saved transcript and does whatever comes next, whether that transcript is new or somebody else's. (docs/adr/0012-agent-loop.md)

## result
- every killed run costs one extra request, the one it died in. 26 became 7.
- the run that gave up now goes back to the queue and drafts the reply.
- with real models, a run started on groq, was stopped after four steps, and was finished by gemini from the saved transcript, with one draft.
- 79 packages became 25, and the image 660 mb became 304.
- 34 guards were broken on purpose, and 8 of them went unnoticed at first. half of those were about a worker that is slow rather than dead: it has lost its lease and does not know it. they have tests now.

## lesson
crashing was the easy half. a dead worker does nothing more; a slow one comes back and carries on, and every save has to ask whether the run is still its own. and the worst failure was not a crash at all. it was an error that somebody turned into a polite sentence and marked as done.
