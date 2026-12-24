# adr-0014: sending approved letters from the freelancer's gmail, once

status: accepted; when the route is fixed was changed by adr-0021 · date: 2026-12-22

## context
approving a message only recorded it: the freelancer copied it into their own mail. the outbox (adr-0009) was built for a real transport and left one thing open. a worker can die after the mail service accepts a letter and before that is recorded, and the job is then run again. an email cannot be rolled back, so the client gets it twice. dying at either of the two points after a direct send gave 2 emails (`docs/perf/gmail-send.md`).

## decision
- **the freelancer's own gmail**, by google's oauth. mail comes from the address the client already knows, and it is free. the google app is a "personal" one: only the account that created it can connect, with no review and no weekly expiry. everyone else keeps the recorded send.
- **a draft first, then send the draft.** the letter is saved as a gmail draft, the draft's id is committed, and only then is that draft sent. gmail removes a draft when it sends it, so a later attempt can tell: the draft is there (not sent, send that one), or it is gone and the letter is among the sent messages (done).
- **when nobody can say, a person is asked.** the draft gone and the letter not in sent means somebody removed one of them. the letter fails with "look in your sent folder", and only a person's retry writes a new draft.
- **the lease is checked in the transaction that records the draft**, the last thing before sending.
- **the card and the approval ask the same function** how a message will go (`letters.route`). the yes checks that the letter can go. transport, address and subject are fixed ten seconds later, when the hold ends and the approval is carried out (at the approval itself, before adr-0021). from then on, a letter meant for gmail is never quietly recorded instead: if gmail is disconnected in between, it fails and says so.
- **permissions: `gmail.compose` and `gmail.readonly`.** drafts need the first. the second is how a sent letter is found.
- **the refresh token is encrypted** (fernet) with a key that is only in the api's environment, together with the workspace it belongs to. the sign-in's `state` is sealed the same way, holds the pkce verifier and lasts ten minutes, so there is no table of pending sign-ins.
- **a daily cap of 20 a workspace**, counted over the last 24 hours under a lock on the mailbox. past it a letter waits without spending attempts. gmail's own "slow down" is waited out the same way.
- **every letter has an opt-out link.** opening it changes nothing, since mail scanners open links; the button on the page does. a person on that list blocks the approval, and is checked again at delivery.

## rejected alternatives
- **`messages.send`, then search before a retry**, with a header of our own to look for. it was the plan. gmail's search does not cover custom headers, and google does not say how soon a message can be searched. a draft leaves nothing to guess in the usual case.
- **our own message-id, searched with `rfc822msgid:`.** google does not document whether gmail keeps an id it is given.
- **`gmail.send` alone.** the lightest permission, and the only one that could be published without a yearly security assessment. it cannot see whether a letter went out, so every crash at the wrong moment would need a person.
- **a sending service such as resend.** it needs a domain of our own to write to arbitrary people, and the mail would not come from the freelancer.
- **a google app in "testing".** up to 100 listed accounts, but each connection lapses after 7 days.
- **a table of opt-out tokens.** the letter's random id is already known only to whoever got the letter.
- **gmail calls queued as jobs for connecting too.** the code google sends back lasts minutes and the browser is between two pages. this is one of two routes that wait for someone else's server, with short timeouts.

## consequences
- a crash between saving a draft and recording its id leaves a stray draft in gmail, and never a second email.
- two workers sending the same draft at the same instant is left to gmail. the lease check makes the window one request wide; it does not close it.
- the tests run against a stand-in for gmail. the parts google does not document were checked on a real account on 2026-12-22 with `scripts/check_gmail.py`: a sent draft is gone and can't be sent again, our header is kept, and an answer joins its thread.
- both permissions are in google's strictest class. opening this to other people's accounts means a review and a yearly assessment.
- disconnecting, or deleting the workspace, asks google to void the token. if google does not answer it is forgotten here all the same.
- losing `TOKEN_KEY` means reconnecting. it can be rotated: several keys, the first one encrypts.
- quotes and invoices start gmail threads of their own, and reminders join their invoice's. replies join the latest thread.
