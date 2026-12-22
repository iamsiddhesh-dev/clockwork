# sending from gmail

`scripts/measure_mail.py`: real approvals and real jobs, against a gmail faked in-process. local stack, 2026-12-22.

## emails a client gets when the worker sending one dies

the worker is ended at one point, its lease runs out and another takes the job over. "direct" calls `messages.send` and then records it, which is what the outbox alone gives. "draft" saves a draft, records its id and sends the draft.

| the worker died | direct | draft |
|---|---|---|
| before the send | 1 | 1 |
| after it, before the answer came back | 2 | 1 |
| after the answer, before recording it | 2 | 1 |

the tests end the worker at nine points, before and after each call to google and at each write, and expect one email every time (`tests/integration/test_gmail.py`).

## what one delivery costs

| | calls to google | database statements |
|---|---|---|
| recorded, not sent | 0 | 22 |
| first letter on a thread | 3 (token, draft, send) | 33 |
| answer on a thread | 4 (one more, to read the thread) | 33 |

statements include the worker's own: upkeep, lease, closing the job.

in gmail's quota a draft is 10 units and a send 100, against 6,000 a minute for each user, so the daily cap of 20 is reached long before it.

## not measured

time against the real gmail, and whether it behaves as documented. `scripts/check_gmail.py` answers the second once an account is connected.
