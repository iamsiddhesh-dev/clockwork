# approvals and the outbox

how a yes becomes one email. code: `decisions.py`, `executor.py`, `delivery.py`, `gmail.py`, `idempotency.py`, `db/018_*.sql`, `db/022_*.sql`, `db/028_*.sql`. decisions: [adr-0009](../adr/0009-idempotent-writes.md), [adr-0014](../adr/0014-gmail-send.md), [adr-0021](../adr/0021-hold-before-sending.md).

## what it promises
- nothing is sent without an approval. `outbox.approval_id` is required and unique, and only the executor writes to the outbox.
- one approval sends at most one email, though the job that sends it can run more than once. the one gap is under [limits](#limits).
- a yes can be taken back for ten seconds.
- a reply drafted before the client's last message is not left waiting for a yes.
- if a letter could not go out, the freelancer is told. a letter meant for gmail is never quietly recorded instead.

## an approval's life

```mermaid
stateDiagram-v2
    [*] --> pending: a tool drafts something
    pending --> held: approve
    held --> pending: undo
    held --> approved: ten seconds later
    approved --> executed: delivered
    approved --> failed: gave up
    failed --> executed: retried
    pending --> rejected: turned down
    rejected --> pending: undo
```

`approved` means carried out, with the letter in the outbox. a few paths are left out of the picture:

- a held approval that cannot be carried out goes back to `pending`, with the reason.
- marking an invoice as paid turns down its waiting reminder, pending or held. if the job finds the invoice already settled, the approval goes straight to `executed` with nothing sent.
- a letter withdrawn before it was sent makes its approval `rejected`.
- a client writing again turns down the reply waiting on that conversation, with the reason on the card. it can be brought back ([adr-0027](../adr/0027-outdated-reply-drafts.md)).

**the hold.** approving writes `held` and queues a `carry_out` job for ten seconds later. nothing else has changed yet, so undo only has to delete that job. undo and the job both lock the job row first and the approval second, so one of them wins. an undo that comes too late gets a `409`.

**carrying it out.** one transaction writes the message, the change to the quote, invoice or deal, the next check-in, the letter in the outbox and the job that delivers it. all of it happens or none of it does.

## why gmail needs two steps
an outbox makes sure a letter is not forgotten. it does not stop one going out twice: if the worker dies between gmail accepting a message and the row being updated, the next worker sees an unsent letter. gmail has no idempotency key to ask for.

but a gmail draft can only be sent once. so the letter is saved as a draft, the draft's id is committed, and then that draft is sent.

```mermaid
sequenceDiagram
    participant W as worker
    participant P as postgres
    participant G as gmail
    W->>P: check again: still owed? opted out? under the cap?
    W->>G: create a draft
    G-->>W: draft id
    W->>P: save the draft id (only if the lease is still held)
    W->>G: send that draft
    G-->>W: sent
    W->>P: letter sent, approval executed (one transaction)
```

on a retry, the saved draft id says how far the last worker got:

| what the retry finds | what it means | what it does |
|---|---|---|
| no draft id | it never got to sending | starts again. at worst a stray draft is left in gmail |
| the draft is still there | not sent | sends that draft |
| the draft is gone, and a recent sent message has our header | sent, but not recorded | records it |
| the draft is gone, and no such message | someone deleted it | stops and asks the freelancer |

every letter carries an `X-Clockwork-Letter` header, which is what the third row looks for.

## checked again before sending
things change between a yes and a send. just before sending, the job looks again:

- the invoice was paid, or the client opted out: the letter is withdrawn, and its draft deleted.
- the mailbox has sent 20 letters in the last 24 hours (the default): the job waits, and no attempt is spent.

an invoice can have only one live reminder, held by a unique index.

## without gmail
when gmail is not connected, or the client has no email address, the letter's transport is `stub`. approving records it, and the freelancer sends it. the button says **Approve** and not **Approve and send**.

## the browser side
a response can be lost after the work was done, and the person clicks again. writes that are one transaction take an `Idempotency-Key`. claiming the key, doing the work and saving the answer are one transaction:

- the same key again gets the saved answer, marked `Idempotency-Replayed: true`.
- the same key at the same moment waits for the first one, then gets its answer.
- the same key on a different request gets a `422`.
- only successes are saved, for 24 hours. a failed request can be tried again with its key.

## numbers
from [measurements](../measurements.md#one-email-even-when-the-server-dies).

- the worker killed after the send: 2 emails when sending directly, 1 through a draft. tests kill it at nine points and expect one email each time, against a stand-in gmail.
- approving answered in 0.11 seconds on the hosted app, and the work was done in 0.96 (medians of 10). that was before the ten-second hold, which now comes on top.

## limits
- if two workers send the same draft at the same instant, it is gmail that decides. it takes a lost lease and very bad timing.
- the search for an already sent letter looks at the 25 most recent sent messages.
- a worker killed in the middle of a real send to gmail has not been tested.
