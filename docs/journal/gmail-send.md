# sending an email once

## problem
approving a message only wrote "sent" on the conversation. the freelancer still had to copy it into their mail. the outbox was ready for a real transport, with a warning in its own docs: delivery is at least once. harmless while nothing is transmitted. not harmless when "at least once" means a client gets the same invoice twice.

## measurement
a stand-in gmail, a real job queue, and a worker ended at three points around the send. sending directly and recording it after: 1 email if it died before the send, 2 if it died after, whether or not the answer had come back. nothing in our own database can fix that. the send happened somewhere else, and the only record of it died with the worker.

## options
- put our own header on each letter and search the mailbox before sending again. that was the plan.
- give each letter our own message-id and search for that.
- save it as a draft first, and send the draft.

## decision
the draft. gmail's search doesn't cover custom headers, and google doesn't say how fast a new message becomes searchable or whether it keeps an id you give it. but it does say what happens to a draft: sending it removes it. so the question "did it go?" has an answer that lives in the same place the sending happened. draft there: not sent. draft gone: look in sent. (docs/adr/0014-gmail-send.md)

one case is left, where the draft is gone and the letter isn't in sent. somebody deleted something. the code could guess, and either guess is sometimes wrong, so it asks the person to look.

## result
- one email at all three points, and at nine in the tests.
- the approval card now says from, to and subject before you click, and that is what is sent.
- every letter has an opt-out link, and there is a cap of 20 a day.
- 27 guards were broken on purpose and 2 went unnoticed: a draft left in a mailbox that is no longer the connected one, and a sealed token passed off as a sign-in. both have tests now.
- checked against google on one real account: a sent draft is gone, can't be sent again, and shows up in sent with our header at the first look. a crash in the middle of a real send has not been tried.

## lesson
"exactly once" across two systems isn't something you build on your own side. you look for a step on the other side that can only happen once, and hang your record on that. here it was a feature nobody thinks of as one: a draft disappears when you send it.
