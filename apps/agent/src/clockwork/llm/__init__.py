"""Every model call goes through here (docs/adr/0011-llm-gateway.md).

- `providers`: who can answer, and what their free allowance is.
- `capacity`: what is left of it, shared by every instance through postgres.
- `client`: one HTTP request to one provider, and what its answer means.
- `router`: the first candidate with capacity, and the next if it fails.
- `schema`: pydantic models as the JSON schemas providers accept.

Messages are in the chat completions format the providers themselves use.
"""
