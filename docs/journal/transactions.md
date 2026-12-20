# approving something could half happen

## problem
approving a quote logs a message, marks the quote sent, moves the deal, and arms a check-in. each was its own http request. nothing tied them together, and no test touched a database.

## measurement
36 integration tests were written first and run against the unchanged code, on real postgres. 17 failed:

- a fault at the last step left the message logged and the quote sent, with the approval marked `failed` and no way to retry.
- six simultaneous approve requests: five succeeded, so the message was recorded five times. approve and reject at once both succeeded.
- four simultaneous "draft a quote" requests wrote four quotes for one deal.
- editing an approval to name another workspace's thread wrote a message into that workspace.
- scheduling a check-in on another workspace's record moved that workspace's task into the caller's.

the 19 that passed pinned behaviour that had to stay the same.

## options
- repair jobs that find half-finished approvals: more code, and it has to guess what was intended.
- postgres functions over the rest client.
- a direct connection and ordinary transactions.

## decision
the last one, see adr-0003.

## result
all 36 pass, plus 6 for the pool and the clock. an approval takes about half as long, despite more round trips (`docs/perf/transactions.md`). while measuring the old code, one approval in 20 failed part way on a dropped connection, so this was not only theoretical.

## what needed care
1. **two actions on one invoice.** approving a reminder locks the approval, then the invoice. marking it paid did the reverse, which can deadlock. paid now takes the approval first.
2. **checking before and after the model call.** drafting a quote takes seconds, so two requests both see "no quote yet". the check runs again with the deal locked.
3. **reading the clock inside a transaction.** it would have taken a second pooled connection while holding the first. with enough approvals at once, all of them wait on each other.
4. **port 5432 was taken.** the first test run reached a different postgres installed on the laptop, which had no tables. compose now publishes 54322.

## lesson
- write the tests against the old code first. they showed which behaviour was broken and which had to stay the same.
- a check and the write it protects belong under the same lock.
