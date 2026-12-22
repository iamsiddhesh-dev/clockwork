# adr-0012: our own agent loop, resumed from a saved transcript

status: accepted · date: 2026-12-22

## context
an agent run was a strands `Agent` call inside a job. its conversation lived in the worker's memory, so when a worker died the next one started from the prompt: it paid for every model reply again, and could choose differently the second time. replies and check-ins had their own guards against being written twice; other tools did not. a killed run took 1 to 6 extra model requests, on a free tier with 100 a day (`docs/perf/agent-loop.md`).

two smaller problems came from the same place. strands catches whatever a tool raises and tells the model about it, so a tool that ran out of model allowance ended as "i could not draft a reply", in a run marked completed. and strands with litellm brought 54 packages and roughly half of the import time, to run a loop.

## decision
- **the loop is ours** (`loop.py`, about 150 lines). it asks the model, runs the tools it asks for one at a time, and stops when a reply asks for none.
- **the transcript is saved as it grows**, in `agent_step`: one chat message per row, step 0 the prompt. a reply is saved, with what it cost, before anything is done about it.
- **what to do next is read off the end of the transcript.** starting a run and resuming one are the same code, so there is no path that only runs after a crash.
- **a tool that writes saves its answer in the transaction of its writes** (`save_result`). both commit or neither does. the next attempt either finds the answer, or finds nothing written.
- **every save holds the job's lease until it commits.** it takes a shared lock on the job row and checks the attempt number, so a worker that lost its lease but is still going cannot add a step or commit a tool's writes.
- **a failure that will pass ends the attempt, not the run.** no capacity or a lost connection sends the job back to the queue, and the next attempt runs that same call. any other failure is told to the model.
- **limits:** 12 replies or 60,000 tokens a run. at the limit the tools are taken away and the model is asked to sum up.
- **structured output** is a tool the model is made to call. an answer that does not fit the schema goes back once with what is wrong.

## rejected alternatives
- **keeping strands and saving its messages from hooks.** the smaller change. but a hook runs after the tool has returned, so the write and its answer cannot commit together, which is the whole problem.
- **steps in `agent_event`.** it is already one row per step. but it is the trace a person reads, streamed to the browser; the transcript has to be exact, including provider signatures, and never leave the api.
- **an idempotency key per step on everything a tool writes.** each tool would need its own unique constraint and its own way to find its earlier answer. one commit covers them all.
- **replaying from the prompt, with guards in each tool.** nothing makes a model choose the same tools twice, so the guards would have to recognise a different draft as the same one.
- **saving the model call inside a tool as well.** it would save one request when a worker dies inside a tool, at the price of a second kind of step.
- **running a reply's tool calls in parallel.** strands did. in order is simpler to resume, and most replies ask for one.

## consequences
- a worker that dies mid-call still loses that one call. a tool that dies before it commits runs again, and pays again for the model call inside it.
- a new tool that writes must call `save_result` last in its transaction. forgetting it does not fail loudly: the tool works, but a crash at the wrong moment repeats its write. `WritingToolTest` has a case for each one.
- a transcript that every provider refuses stays refused on each retry, and the job ends in the dead letter list.
- steps are deleted with their job, two weeks after it succeeds. a dead job keeps its steps, so it can be retried from where it stopped.
- two workers on one run is still possible for a moment after a lease runs out. the late one's work is thrown away.
- we now own what strands did for us: tool schemas, broken arguments, tool names with markup in them.
