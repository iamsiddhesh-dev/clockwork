# a free-tier change broke the capacity model

## problem
the design assumed groq's free tier: separate per-minute budgets per model and about 1,000 requests a day. that allowance fell to 100 a day per model. with one provider and one call per posting, a couple of visitors could stop the product for the rest of the day.

## measurement
scoring five postings took 6 to 7 requests, not 5. the ledger counted invocations, so the extra requests had never been visible.

## options
- pay: ruled out, no card.
- add providers: more allowance, different failure shapes.
- spend less: filter in code before the model, and put several postings in one call.

## decision
both of the last two. see adr-0002.

## result
five postings in one request and about a third of the input tokens (`docs/perf/llm-fallback.md`). a refused provider now falls through to the next, and the demo flow completes with groq switched off.

one model in the first chain, gemini flash, was removed after its first real calls: it worked, but took a minute or more. a fallback that is too slow for the request's time limit is not a fallback.

## what broke on the way
all three were invisible to unit tests with fake models and showed up in the first live runs.

1. **the model wrote `null` for empty lists.** validation rejected it and each rejection was another request. `null` is now read as an empty list.
2. **a gemini failure did not fall through.** litellm only sends a gemini request when the stream is read, after strands has announced "message start", so the failure looked like a half-finished reply. a provider is now committed to only once something after "message start" arrives.
3. **every fallback to groq failed with `tool_use_failed`.** litellm rewrites tool schemas in place when converting them for gemini, so groq received the rewritten schema and rejected the model's own tool call. it surfaced as `ValueError: invalid literal for int()`. each provider now gets its own copy.

## lesson
- count what the provider counts. the limit is on requests, and the ledger recorded something else.
- a fallback path is code that only runs when something else is already wrong. run it on purpose, against the real libraries, before relying on it.
