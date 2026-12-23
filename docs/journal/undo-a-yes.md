# undo, when the yes has already done everything

## problem
the app was being redrawn, and one line of the new design was an undo beside every approval. approving is the one button here that reaches a client, so it is the one that most needs taking back.

there was nothing to take back. the approve request marked the quote sent, moved the deal, wrote the message on the conversation, scheduled the check-in and queued the email, in one transaction. that was a fix from earlier (`transactions.md`): a yes that half happened was worse than one that all happened.

## measurement
- for one approved quote, the quote, the deal, the conversation, the check-in and the outbox had all changed before any email had gone.
- the email itself left up to a minute later, because on the live site a cron wakes the worker each minute. so an undo that stopped the email would often have worked, and left behind a quote marked sent, a deal marked quoted and a check-in asking a client about a quote they never got.

## options
- hold the email only.
- a ten-second timer in the page, then approve.
- hold the whole approval, on the server.

## decision
the whole approval. a yes marks the card held and queues a job for ten seconds later. nothing else changes until the job runs, so undo has one thing to put back. (`docs/adr/0021-hold-before-sending.md`)

the hard part is the last instant, when the undo and the worker arrive together. both lock the job's row and then the card's, in that order, so one waits and then sees what the other did. the card also names the one job allowed to carry it out: without that, a job left from a yes that was taken back could act on the next yes and cut its ten seconds short.

## result
- undo within the hold leaves no trace but a line in the activity list saying it was taken back.
- the race is tested against a real postgres, undo and worker at once: the letter goes once or not at all, and the undo is told which.
- 103 tests failed when the hold went in, nearly all because they checked what was true the moment approve answered. each now says yes and then ends the hold.
- the page says "you can still undo this" and not "sends in 7 seconds", because the server cannot promise the second.

two things only showed when it was used on a screen. a letter approved without gmail connected said "on its way", when it was the person's to send. and the new approvals page read four lists every five seconds, which would have undone the cut in function calls made the same week: it now asks for the small summary and reads its lists only when that has changed, 43,000 calls a month for a tab left open, from 86,000.

## lesson
an undo is only as good as the place it is put. ask what is already true when the button is pressed, and hold before the first of it, not the last.
