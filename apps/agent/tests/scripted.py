"""A model that says what a test tells it to, in place of `get_model`."""

import json
from contextlib import contextmanager
from unittest.mock import patch

from clockwork.llm.client import Reply
from clockwork.llm.providers import Budget, Candidate

FAKE = Candidate("groq", "groq/fake", (1.0, 2.0), Budget("fake"))


def call(name: str, arguments: dict | str, **extra) -> dict:
    if not isinstance(arguments, str):
        arguments = json.dumps(arguments)
    function = {"name": name, "arguments": arguments}
    return {"id": f"call_{name}", "type": "function", "function": function, **extra}


def says(text: str) -> Reply:
    return Reply(text, [], "stop", 10, 5, candidate=FAKE)


def asks_for(*calls: dict) -> Reply:
    return Reply("", list(calls), "stop", 10, 5, candidate=FAKE)  # "stop": as gemini says


class ScriptedModel:
    """Its nth reply is for a transcript that already has n of them, so a run
    that is picked up again gets the same script and not the next one along.
    Something to raise is raised once."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests: list[dict] = []

    def complete(self, messages, *, tools=None, tool_choice=None) -> Reply:
        self.requests.append({"messages": messages, "tools": tools, "tool_choice": tool_choice})
        at = sum(m["role"] == "assistant" for m in messages)
        if isinstance(self.replies[at], Exception):
            raise self.replies.pop(at)
        return self.replies[at]


@contextmanager
def agent_model(*replies):
    """The agent's own model. What the tools ask is patched where they ask it."""
    model = ScriptedModel(*replies)
    with patch("clockwork.agent.get_model", return_value=model):
        yield model
