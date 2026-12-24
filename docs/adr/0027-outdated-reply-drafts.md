# adr-0027: a client's new message puts the waiting reply aside

status: accepted · date: 2026-12-24

## context
a drafted reply stayed waiting after the client wrote again. it could be approved and sent, answering a message that was no longer their last, and then the new message's own draft sat beside it.

## decision
saving a client's message, from gmail or pasted in, turns down the replies waiting on that conversation in the same transaction, with the reason on the card. a draft being written while the message arrives is not queued. an agent run that finds a reply already waiting returns it instead of drafting a second.

## rejected alternatives
- **refuse at approval time:** the outdated card stays in the list looking ready, and the yes fails only after it is pressed.
- **replace the old card when the new draft is ready:** with no model free the new draft can be hours away, and the old one stays approvable all that time.
- **a new `superseded` status:** needs a migration and a branch wherever a status is read. a turned-down card already does what is wanted, including coming back, and only these carry a reason.

## consequences
- a put-aside card can be brought back, unless a newer draft has taken its place. edits made to it are kept.
- if the new run fails, nothing waits on the conversation until it is retried.
- only replies. a waiting quote stays: putting it aside voids the drafted quote, which is a bigger step.
- a yes already given is not stopped: a message arriving in the ten-second hold does not call the letter off.
