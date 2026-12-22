"""The router dressed as a Strands model.

The only module here that knows Strands: it turns its messages into the chat
completions format, and a reply into the events its loop expects.
"""

import json
from collections.abc import AsyncGenerator
from typing import Any
from uuid import uuid4

from strands.models import Model

from .client import Reply
from .router import Router, Usage


class GatewayModel(Model):
    def __init__(self, router: Router):
        self._router = router

    def usage(self) -> list[Usage]:
        return self._router.usage()

    def get_config(self) -> Any:
        return {"model_id": self._router.candidates[0].model_id}

    def update_config(self, **model_config: Any) -> None:
        raise NotImplementedError("a role's models are set in models.py")

    def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        # Deprecated in Strands, which asks for it through `stream` with a tool.
        raise NotImplementedError("pass structured_output_model to the agent")

    async def stream(
        self, messages, tool_specs=None, system_prompt=None, *, tool_choice=None, **kwargs
    ) -> AsyncGenerator[Any, None]:
        # This blocks the event loop, which Strands starts for one agent and
        # which has nothing else to do while its model is thinking.
        reply = self._router.complete(
            to_chat(messages, system_prompt),
            tools=[_tool(spec) for spec in tool_specs or []] or None,
            tool_choice=_tool_choice(tool_choice),
        )
        for event in _events(reply):
            yield event


def to_chat(messages: Any, system_prompt: str | None) -> list[dict]:
    chat: list[dict] = [{"role": "system", "content": system_prompt}] if system_prompt else []
    for message in messages:
        text, calls = [], []
        for block in message["content"]:
            if "text" in block:
                text.append(block["text"])
            elif "toolUse" in block:
                calls.append(_tool_call(block["toolUse"]))
            elif "toolResult" in block:
                # Before any text in the same message: a result has to come
                # straight after the call it answers.
                chat.append(_tool_result(block["toolResult"]))
            elif "reasoningContent" not in block:
                raise TypeError(f"cannot send a {next(iter(block))} block to a model")
        out: dict = {"role": message["role"]}
        if text:
            out["content"] = "\n".join(text)
        if calls:
            out["tool_calls"] = calls
        if text or calls:
            chat.append(out)
    return chat


def _tool_call(use: dict) -> dict:
    call = {
        "id": use["toolUseId"],
        "type": "function",
        "function": {
            "name": use["name"], "arguments": json.dumps(use["input"], ensure_ascii=False),
        },
    }
    if signature := use.get("reasoningSignature"):
        call["extra_content"] = {"google": {"thought_signature": signature}}
    return call


def _tool_result(result: dict) -> dict:
    return {
        "role": "tool",
        "tool_call_id": result["toolUseId"],
        "content": "\n".join(
            block["text"] if "text" in block else json.dumps(block["json"], ensure_ascii=False)
            for block in result["content"]
        ),
    }


def _tool(spec: dict) -> dict:
    return {
        "type": "function",
        "function": {
            "name": spec["name"],
            "description": spec["description"],
            "parameters": spec["inputSchema"]["json"],
        },
    }


def _tool_choice(choice: dict | None) -> Any:
    if not choice or "auto" in choice:
        return None
    if "tool" in choice:
        return {"type": "function", "function": {"name": choice["tool"]["name"]}}
    return "required"


def _events(reply: Reply) -> list[dict]:
    events: list[dict] = [{"messageStart": {"role": "assistant"}}]
    if reply.text:
        events += [
            {"contentBlockStart": {"start": {}}},
            {"contentBlockDelta": {"delta": {"text": reply.text}}},
            {"contentBlockStop": {}},
        ]
    for call in reply.tool_calls:
        use = {"name": call["function"]["name"], "toolUseId": call.get("id") or f"call_{uuid4().hex}"}
        signature = ((call.get("extra_content") or {}).get("google") or {}).get("thought_signature")
        if signature:
            use["reasoningSignature"] = signature
        arguments = call["function"].get("arguments") or "{}"
        events += [
            {"contentBlockStart": {"start": {"toolUse": use}}},
            {"contentBlockDelta": {"delta": {"toolUse": {"input": arguments}}}},
            {"contentBlockStop": {}},
        ]
    # Gemini finishes with "stop" even when it has asked for a tool.
    stop = (
        "max_tokens" if reply.finish_reason == "length"
        else "tool_use" if reply.tool_calls
        else "end_turn"
    )
    usage = {
        "inputTokens": reply.input_tokens,
        "outputTokens": reply.output_tokens,
        "totalTokens": reply.input_tokens + reply.output_tokens,
    }
    return [
        *events,
        {"messageStop": {"stopReason": stop}},
        {"metadata": {"usage": usage, "metrics": {"latencyMs": 0}}},
    ]
