"""Every model call goes through here (docs/adr/0011-llm-gateway.md).

- `providers`: who can answer, and what their free allowance is.
- `capacity`: what is left of it, shared by every instance through postgres.
- `client`: one HTTP request to one provider, and what its answer means.
- `router`: the first candidate with capacity, and the next if it fails.
- `strands_model`: the router dressed as a Strands model.

Messages are in the chat completions format the providers themselves use.
Only `strands_model` knows that Strands exists.
"""
