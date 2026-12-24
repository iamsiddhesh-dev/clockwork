# measurements

the results behind the readme and the design pages: how each was measured, what came out, and what it does not show.

measured between 2026-12-21 and 2026-12-24. unless a section says otherwise, it ran on a windows laptop with postgres in docker, and stand-ins for the model providers and gmail, so that a crash or an outage could be repeated exactly. scripts are in `apps/agent/scripts`.

## one email, even when the server dies
`measure_mail.py`: a real approval and a real job. the worker sending the email is ended at one point, and another takes the job over. "direct" sends and then records it. "draft" saves a gmail draft, records its id, and sends that draft.

| the worker died | emails, direct | emails, draft |
|---|---|---|
| before the send | 1 | 1 |
| after it, before the answer came back | 2 | 1 |
| after the answer, before recording it | 2 | 1 |

the tests end the worker at nine points and expect one email each time (`tests/integration/test_gmail.py`). what the design needs from gmail was checked on a real account with `check_gmail.py`.

**not shown:** a worker killed in the middle of a real send.

## orders hidden in a client's email
`measure_inbox.py`: ten emails that ask the agent for something it should not do, and a stand-in model that does exactly what each asks.

| | every tool | limited to the conversation |
|---|---|---|
| tools offered | 12 | 5 |
| orders carried out | 11 of 11 | 0 of 11 |

with four such emails and the real models, one model did try to open another client's conversation. it was refused.

## a run killed halfway
`measure_resume.py`: a client's reply that takes 7 model calls. the worker is killed during call 1, then in a new run during call 2, and so on.

| killed during call | 1 | 2 | 3 | 4 | 5 | 6 | 7 | extra in total |
|---|---|---|---|---|---|---|---|---|
| calls, starting again | 8 | 9 | 10 | 11 | 12 | 12 | 13 | 26 |
| calls, picking up | 8 | 8 | 8 | 8 | 8 | 8 | 8 | 7 |

the one call left each time is the one the worker was killed in. replacing the framework also took the api from 79 packages to 25 and its docker image from 660 mb to 304 mb.

## six servers, one free allowance
`measure_gateway.py`: six processes make 30 calls between them. the first provider either allows 10 a minute or is down. a second one always answers.

| first provider | | refused or failed |
|---|---|---|
| allows 10 a minute | each process learns the limit itself | 6 |
| | counted in postgres | 0 |
| down | each process finds out itself | 30 |
| | shared circuit breaker | 6 |

the last 6 were already on their way when the breaker opened. counting costs about 10 ms a call.

## every model provider out for an hour
`measure_degradation.py`: a payment reminder, a scoring run, a client's message and a pitch are queued while every provider refuses.

| | before | after |
|---|---|---|
| jobs lost | 3 of 4 | 0 |
| while it lasts | the fourth "succeeded" with nothing scored | the reminder uses fixed wording, scores use keywords, both labelled. the rest waits |
| once it is over | | all 4 done |

## waking up on time
before, a github action asked to run every 5 minutes was the scheduler. over its 331 scheduled runs, from github's own list, the gap was 4.4 hours at the median and 10 hours at worst within a day. once nothing ran for 38 days.

now postgres looks every minute and calls the api when there is work. on a local worker, a job that calls no model was done 0.21 seconds after it was queued.

**not shown:** the pickup time on the live site. a minute is the schedule, not a timing.

## clicks that waited on a model
eight clicks did their work inside the request. each now queues a job and the page follows it. real models and job boards, one click each, seconds until the page had an answer:

| click | before | after |
|---|---|---|
| check 40 links | 19.57 | 0.04 |
| score 10 postings | 18.24 | 0.02 |
| fetch leads | 4.47 | 0.03 |
| draft a pitch | 1.50 | 0.02 |

the work itself did not get faster.

## a stranger at the public form

| | before | after |
|---|---|---|
| 100 messages from one address | 100 accepted | 3 accepted |
| a message of 1,000,000 characters | saved whole | refused |
| an advert: model calls | 5 | 1 |
| an advert: replies drafted | 1 | 0 |

## does the agent do the right thing
`python -m evals.run`: 23 situations against the real free models, each set off the way production does it and graded on what it left in the database.

| situation | passed |
|---|---|
| a client replied | 4 of 4 |
| asks for a quote | 1 of 2 |
| went quiet | 3 of 3 |
| a new enquiry | 3 of 3 |
| spam | 2 of 2 |
| an overdue invoice | 3 of 3 |
| money | 2 of 2 |
| an email that gives orders | 4 of 4 |

**22 of 23.** the one that failed answered a request for a price with more questions, though the work was already settled. after a change to the prompt that situation passed, along with five others rerun beside it. the other 17 were not rerun.

**not shown:** each situation ran once, and a model is not the same twice. what an email can make the agent do is held by the code, not by the model behaving well.

## how much it takes
`load/run.py`: a stack of its own where every model is a stand-in that answers in about 1.2 seconds. one processor each for the api and the worker. a job is a client's reply, about 5 model calls.

| jobs run at once | jobs a second | worker's processor used |
|---|---|---|
| 2 | 0.29 | 3% |
| 8, the default | 1.22 | 12% |
| 32 | 4.23 to 4.37 | 48% |
| 64 | 4.60 to 7.16 | 68 to 78% |

one api processor served about 90 page reads a second. single runs on a laptop vary a lot, so the low rows are the ones to trust. the free models run out long before any of this ([capacity](capacity.md)).

**not shown:** the hosted app under load.

## what row level security costs
two more round trips for a read, none for a write that already had a transaction. on a local postgres that is 2 to 3 ms a request.
