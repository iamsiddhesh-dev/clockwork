# agent loop

the agent is a conversation with a model that can call tools. this page is about how it survives the server dying halfway. code: `loop.py`, `steps.py`, `agent.py`, `context.py`, `db/020_*.sql`. why not a framework: [adr-0012](../adr/0012-agent-loop.md).

## the idea
the transcript is saved as it grows, and the last line of it says what to do next. starting and resuming are the same code, because the loop never asks which one it is doing.

```mermaid
flowchart TD
    load["load the saved transcript"] --> last{"what does it<br/>end with?"}
    last -->|"the prompt, or every call answered"| ask["ask the model"]
    ask --> saveReply["save the reply, its cost<br/>and a trace event"]
    saveReply --> last
    last -->|"a call with no answer"| run["run that tool"]
    run --> saveTool["the tool's writes and its answer,<br/>saved together"]
    saveTool --> last
    last -->|"a reply with no calls"| done([finished])
```

each line is a row in `agent_step`, keyed by run and step number. step 0 is the prompt. a reply is saved before anything it asks for is done. tool calls in one reply run in order, one at a time.

## where it can die

| the server dies | what the next worker finds | cost |
|---|---|---|
| while the model is answering | a transcript ending in answered calls, so it asks again | one model reply |
| after the reply is saved | a call with no answer, so it runs the tool | nothing |
| inside a tool, before its commit | the same, and none of the tool's writes | the tool's own model call, if it makes one |
| after a tool's commit | the call answered, so it goes on | nothing |

there is no row for "the tool wrote but the transcript does not know". a writing tool calls `save_result(conn, result)` last in its own transaction, so its writes and its answer commit together or not at all. a test fails if a writing tool leaves it out.

## a slow worker
a worker can lose its lease without dying, and come back. every save first holds the job with its fence ([job queue](job-queue.md)). if the lease is gone, or another worker has already written that step, the save raises `LostRun`, the transaction rolls back and the worker drops the run.

## who sees an error
- **the model** is told when a tool says no: not found, not allowed, bad input, or a bug in the tool. it can choose something else.
- **the queue** gets passing failures: no model has room, the database went away. the attempt ends, and the same call runs again later. told about these, a model would apologise and finish, and the work would be marked done.

## limits on a run
at most 12 replies and 60,000 tokens. the 12th reply is asked for without tools, so a run ends in words and not in the middle of something.

## which tools it gets
there are twelve. a run set off by a client's message or email gets five: read the thread, extract requirements, qualify the lead, draft a reply, draft a quote. the code checks that each id belongs to that conversation. none of the twelve can send, accept a quote or mark an invoice paid.

this limit is the defence against instructions hidden in an email. the prompt also asks the model to ignore them, but nothing depends on it. with a stand-in model that does whatever ten such emails ask, all 11 of its calls were carried out when it had every tool, and none when it had the five ([measured](../measurements.md#orders-hidden-in-a-clients-email)).

the transcript also remembers that a client's words were read, so a resumed run keeps to the providers that may see them ([llm gateway](llm-gateway.md)).

## two ways in
- **someone is waiting:** the route opens the run and queues a job with its id. the worker closes the run and the job in one transaction.
- **a check-in came due:** the job opens its own run. a later attempt finds that run and goes on with it.

`agent_event` is a separate table: the trace a person reads. nothing resumes from it.

## numbers
from [measurements](../measurements.md#a-run-killed-halfway), with a fake provider and a worker killed at each of a run's seven model calls.

- extra model requests over the seven crashes: 26 before, 7 after, one for each.
- packages 79 to 25, image 660 mb to 304 mb.

## limits
- the reply in flight is always lost, because answers are not streamed.
- steps are deleted with their job, 14 days after it succeeds. the trace stays.
- one run is one worker at a time. tools do not run in parallel.
