"""The agent loop: ask the model, run the tools it asks for, until it answers.

It keeps no state of its own. What to do next is read off the end of the
saved transcript (steps.py):

- no reply yet, or every tool call answered: ask the model;
- a tool call without an answer: run that tool;
- a reply that asks for nothing: that is the answer.

So starting a run and picking up one that somebody else left are the same
code, and there is no resume path that only runs after a crash.

A tool that fails tells the model why, and the model decides what to do about
it. A failure that will pass (no capacity, a lost connection) is not the
model's problem: it ends this attempt, the job goes back to the queue, and
the next attempt runs that same call again.
"""

import json
import logging
import re
import time
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from .audit import log_event
from .context import next_event_seq
from .db import transaction
from .ledger import record_usage
from .llm.client import Reply
from .llm.router import Router
from .models import Role
from .repo import NotFound, runs
from .retry import call_with_retry, transient_error
from .steps import Call, LostRun, Steps, answering, as_content
from .tools.tool import Tool

logger = logging.getLogger("clockwork.agent")

#: The most a run may ask of its model. Answering a client takes about three
#: replies and 7,000 tokens, so a run that gets here is going round in circles.
MAX_REPLIES = 12
MAX_TOKENS = 60_000
#: Asked for at the limit, with the tools taken away.
WRAP_UP = "Stop here. Say in one or two plain sentences what you did and what is left to do."


def run_loop(
    steps: Steps, *, model: Router, role: Role, tools: Mapping[str, Tool], system_prompt: str
) -> str:
    """Carry the run on to its answer, which is returned."""
    while True:
        reply, answered = _last_reply(steps.messages)
        if reply is not None:
            calls = reply.get("tool_calls") or []
            if not calls:
                return reply.get("content") or ""
            if answered < len(calls):
                _run_tool(steps, calls[answered], tools)
                continue
        _ask(steps, model=model, role=role, tools=tools, system_prompt=system_prompt)


def _last_reply(messages: list[dict]) -> tuple[dict | None, int]:
    """The model's latest message, and how many of its calls are answered."""
    for back, message in enumerate(reversed(messages)):
        if message["role"] == "assistant":
            return message, back
    return None, 0


def _ask(
    steps: Steps, *, model: Router, role: Role, tools: Mapping[str, Tool], system_prompt: str
) -> None:
    replies = sum(m["role"] == "assistant" for m in steps.messages)
    last = replies >= MAX_REPLIES - 1 or steps.tokens >= MAX_TOKENS
    messages = [{"role": "system", "content": system_prompt}, *steps.messages]
    if last:
        messages.append({"role": "user", "content": WRAP_UP})
    started = time.monotonic()
    reply = call_with_retry(lambda: model.complete(
        messages, tools=[tool.spec for tool in tools.values()],
        tool_choice="none" if last else None,
    ))
    message, tokens = _message(reply, final=last), reply.input_tokens + reply.output_tokens
    with transaction() as conn:
        steps.save(conn, message, tokens=tokens)
        cost = record_usage(
            conn, user_id=steps.user_id, run_id=steps.run_id, role=role, replies=[reply]
        )
        runs.log_event(
            conn, run_id=steps.run_id, user_id=steps.user_id, seq=next_event_seq() or 0,
            kind="model_call", tool_name=None, payload={"step": len(steps.messages)},
            rationale=f"{role.value} model · {reply.model_id}",
            latency_ms=int((time.monotonic() - started) * 1000),
            input_tokens=reply.input_tokens, output_tokens=reply.output_tokens, cost_usd=cost,
        )
    steps.saved(message, tokens=tokens)


def _message(reply: Reply, *, final: bool) -> dict:
    """The reply as every later request will repeat it. What one provider let
    through, another may refuse, and a saved message is sent for good."""
    message: dict[str, Any] = {"role": "assistant"}
    if reply.tool_calls and not final:
        message["tool_calls"] = [_tool_call(call) for call in reply.tool_calls]
    if reply.text or "tool_calls" not in message:
        message["content"] = reply.text.replace("\0", "")  # postgres cannot store one
    return message


def _tool_call(call: dict) -> dict:
    name, arguments = call["function"]["name"], call["function"].get("arguments") or "{}"
    try:
        if not isinstance(json.loads(arguments), dict):
            arguments = "{}"
    except ValueError:
        arguments = "{}"  # cut off; the tool will say what is missing
    # gpt-oss sometimes runs its own markup into the name: `recall<|channel|>`.
    name = re.split(r"[^\w-]", name, maxsplit=1)[0] or "unnamed"
    return call | {
        "id": call.get("id") or f"call_{uuid4().hex}",
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


def _run_tool(steps: Steps, asked: dict, tools: Mapping[str, Tool]) -> None:
    name, arguments = asked["function"]["name"], asked["function"]["arguments"]
    log_event(
        run_id=steps.run_id, user_id=steps.user_id, seq=next_event_seq() or 0,
        kind="tool_call", tool_name=name, payload={"input": json.loads(arguments)},
    )
    call = Call(steps, asked["id"], name)
    failed = False
    try:
        if name not in tools:
            raise ValueError(f"there is no tool called {name}")
        with answering(call):
            content = as_content(tools[name](arguments))
    except Exception as exc:
        # An answer that was saved and did not commit is not one to replace.
        if call.message or isinstance(exc, LostRun) or transient_error(exc):
            raise
        if not isinstance(exc, (ValueError, NotFound)):  # how a tool says no
            logger.exception("%s failed", name)
        content, failed = f"Error: {exc}", True
    if call.message is None:
        with transaction() as conn:
            call.answer(conn, content, error=failed)
    assert call.message is not None
    steps.saved(call.message)
