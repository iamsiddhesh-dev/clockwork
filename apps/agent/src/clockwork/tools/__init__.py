"""Every tool the agent can call. Each is an ordinary function that returns
a dict; its signature and docstring are what the model is told (tool.py). It
raises `ValueError` or `NotFound` to say no, and the model reads the reason.

One that writes must save its result with its writes (steps.py), or a run
that is picked up half way may do it twice. tests/integration/test_agent_loop.py
kills each of them to check."""

from .approvals import create_approval
from .batch_a import (
    draft_reply,
    extract_requirements,
    get_thread,
    log_message,
    qualify_lead,
    recall,
)
from .money import chase_payment, draft_invoice, draft_quote
from .pitching import draft_pitch
from .scheduling import schedule_task
from .sourcing import score_fit
from .tool import Tool

ALL_TOOLS = {
    fn.__name__: Tool(fn)
    for fn in (
        recall,
        get_thread,
        log_message,
        extract_requirements,
        qualify_lead,
        draft_reply,
        schedule_task,
        score_fit,
        draft_pitch,
        draft_quote,
        draft_invoice,
        chase_payment,
    )
}

__all__ = ["ALL_TOOLS", "create_approval"]
