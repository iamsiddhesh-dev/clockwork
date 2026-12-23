# two questions the tests could not answer

## problem
nobody knew how much the app could take, or whether a changed prompt or model still did the right thing. the tests use a scripted model, so they prove the code and say nothing about either.

## measurement
the free models allow about a hundred requests a day, so load cannot go on them. with a stand-in that answers after 1.2 s, the worker finished **0.29 jobs a second**, and a client's reply waited 104 s for its turn, while the worker used 3% of its processor.

## options
- more worker processes: more memory and more database pools, to wait on the same thing.
- rewrite the worker on asyncio: every handler and tool, for the same waiting.
- more lanes on threads.

for the second question: have a model grade the drafts, or grade what the run leaves in the database.

## decision
8 lanes, one kept for jobs a person is waiting for. evals that send 23 situations (a client replied, went quiet, asked for a price, spam, an order hidden in an email, an overdue invoice) through the real jobs and the real free models, and grade cards, tool calls and held messages. (docs/adr/0018-load-tests-and-evals.md)

## result
- 1.22 jobs a second at 8 lanes, the same job time. it keeps rising to about 7 at 64, where the worker's processor is the limit.
- 22 of 23 situations right. the one that fails: asked for a price with everything settled, the agent asks five more questions. the message that starts its run says "draft a reply", and it does. the sentence now says when a quote is wanted, and the two price situations and the four reply ones pass.
- the free stack holds about 7 freelancers using it daily. the models' requests run out at about 33 replies a day; one worker could draft 100,000.
- the second thing to run out was not expected: the approvals page asks the server every 5 seconds, and two left open use the month's free function calls.

two wrong turns. the connection pool looked like the next limit, since the database never ran more than six statements at once; raising it did nothing for the rate. and the same test gave 4.60 and 7.16 jobs a second an hour apart, because the laptop was busy with its antivirus. a single run would have been a confident wrong number either way.

## lesson
measure the thing you are about to fix, then measure the measurement. and capacity is set by the smallest allowance, which here is nowhere near the code.
