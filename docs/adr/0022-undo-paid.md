# adr-0022: "mark as paid" keeps what it changed, so it can be taken back

status: accepted · date: 2026-12-24

## context
marking an invoice paid changes five things at once: the invoice, the deal (won), the next payment check (cancelled), the reminders waiting or held (turned down), and, at delivery, an approved reminder not yet sent (withdrawn). a mistaken click could not be taken back, and the old state could not be worked out afterwards: a deal that says `won` does not say what it was.

background jobs write reminders while this goes on. testing the undo showed a hole that predated it: a reminder being written when the invoice was marked paid was still saved. it could not be sent, but it sat in approvals.

## decision
- the mark writes what it is about to change to `invoice.before_paid`, in the same transaction.
- `POST /invoices/{id}/paid/undo` restores exactly that. it names the mark by its `paid_at`, so an old undo cannot take back a later payment.
- a reminder comes back waiting for a yes, never held or sent. one the person had rejected stays rejected, and a newer reminder is kept in place of the old one.
- a check is waiting again for the same date, even if it ran while the invoice was paid. one that was already with a job is moved by a millisecond, so it is a new firing whatever that job does next.
- marking paid ends a held reminder's job and run itself, so an undo inside the hold leaves nothing running.
- three races are closed: saving a drafted reminder locks the invoice and checks it is unpaid; the mark looks for reminders again once it holds the invoice; delivery waits for a mark or an undo before it decides.
- locks go job, approval, invoice, as elsewhere.

## rejected alternatives
- **holding the payment for ten seconds**, as an approval is held: nothing to restore. but a reminder could still go to a client in that window, and the money page would lag behind the click.
- **delaying the request in the page**: no backend. a closed tab loses the mark.
- **working the old state out from the run history**: the history is prose, and does not record what the check's status was.

## consequences
- an approved reminder withdrawn before the undo stays withdrawn. the next check drafts a new one.
- there is no time limit on the server; the page offers undo only in the message that follows the mark.
- an invoice marked paid before this cannot be taken back, and says so.
- migration `029` must be applied before this api is deployed.
- `tests/integration/test_unpaid.py`: each protection above has a test that fails without it.
