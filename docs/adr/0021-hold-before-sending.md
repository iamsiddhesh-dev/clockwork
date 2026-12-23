# adr-0021: a yes is held ten seconds before anything happens

status: accepted · date: 2026-12-23

## context
approving a card did everything at once. inside the request the quote was marked sent, the deal moved, the message was written on the conversation and the letter was put in the outbox. there was nothing left to take back, and a slip of the finger went to a client.

on the live site no process waits for work: `pg_cron` wakes the worker once a minute.

## decision
- approving marks the card `held` and queues one `carry_out` job for ten seconds later. nothing else changes until that job runs. it does what the approve request used to do, and queues the letter.
- undo puts the card back to `pending` and cancels the job.
- the two race, so both lock the job's row first and then the card's. whichever is second sees what the first did: an undo that is late is told so (409), a job whose yes was taken back finds nothing to do.
- the card names the one job that may carry it out (`held_job`). a job left from an earlier yes cannot act on a later one.
- the hold is a row in the database. closing the tab neither sends early nor loses the yes.
- what could have changed while it was held (the address, an opt-out, an invoice paid) is checked when the yes is given and again when it is carried out. if it can no longer be sent the card comes back with the reason on it.
- a rejection happens at once and can be brought back, because nothing outside the app saw it.

## rejected alternatives
- **holding only the email** (a delay on the outbox): the smallest change. but the quote would already be marked sent and the deal moved, and after an undo they would still say so. undoing each of those by hand is a second executor that has to stay the mirror of the first.
- **a timer in the page** that calls approve after ten seconds: no backend at all. a closed tab or a sleeping phone loses the yes, and the person was told it was approved.
- **a longer hold**, or one that can be set: ten seconds is for noticing a mistake. thinking belongs before the yes.

## consequences
- a letter leaves between ten seconds and about a minute after the yes, because the worker wakes each minute. an undo works for as long as it has not been carried out. the page says "you can still undo this" and promises no second.
- approve answers 202 with a run to follow. what used to be true when it answered is now true when that run ends.
- a held reminder counts as a live one, so a second reminder for the same invoice cannot be drafted meanwhile.
- the approval gate is unchanged: only the executor acts, only after a person said yes, and now ten seconds later.
- migration `028` must be applied before this api is deployed: it reads the new columns.
