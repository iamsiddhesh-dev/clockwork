"""The gateway driven by a real Strands agent, with scripted replies."""

import json
import unittest

from pydantic import BaseModel
from strands import Agent, tool

from clockwork.llm.client import Reply
from clockwork.llm.errors import ProvidersUnavailable
from clockwork.llm.strands_model import GatewayModel, _events, to_chat
from clockwork.retry import root_rate_limit_error
from tests.test_llm_router import FIRST

SIGNED = {"google": {"thought_signature": "abc"}}


def call(name: str, arguments: dict, **extra) -> dict:
    function = {"name": name, "arguments": json.dumps(arguments)}
    return {"id": f"call_{name}", "type": "function", "function": function, **extra}


def says(text: str) -> Reply:
    return Reply(text, [], "stop", 10, 5)


def asks_for(*calls: dict) -> Reply:
    return Reply("", list(calls), "stop", 10, 5)  # "stop": what gemini says here


class ScriptedRouter:
    candidates = [FIRST]

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def complete(self, messages, *, tools=None, tool_choice=None):
        self.requests.append({"messages": messages, "tools": tools, "tool_choice": tool_choice})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@tool
def lookup(name: str) -> dict:
    """Look up a client.

    Args:
        name: who
    """
    return {"company": f"{name} Ltd"}


class Verdict(BaseModel):
    score: int


class TestGatewayModel(unittest.TestCase):
    def run_agent(self, *replies, tools=(), **kw):
        self.router = ScriptedRouter(*replies)
        agent = Agent(
            model=GatewayModel(self.router), tools=list(tools), system_prompt="be brief",
            callback_handler=None,
        )
        return agent("hello", **kw)

    def test_a_reply_and_its_tokens(self):
        result = self.run_agent(says("hi there"))
        self.assertEqual(str(result).strip(), "hi there")
        self.assertEqual(result.metrics.accumulated_usage["inputTokens"], 10)
        self.assertEqual(self.router.requests[0]["messages"], [
            {"role": "system", "content": "be brief"}, {"role": "user", "content": "hello"},
        ])

    def test_a_tool_call_goes_round_with_its_signature(self):
        asked = call("lookup", {"name": "Dana"}, extra_content=SIGNED)
        result = self.run_agent(asks_for(asked), says("done"), tools=[lookup])
        self.assertEqual(str(result).strip(), "done")
        first, second = self.router.requests
        self.assertEqual(first["tools"][0]["function"]["name"], "lookup")
        assistant, answer = second["messages"][2:]
        self.assertEqual(assistant, {"role": "assistant", "tool_calls": [asked]})
        self.assertEqual((answer["role"], answer["tool_call_id"]), ("tool", "call_lookup"))
        self.assertIn("Dana Ltd", answer["content"])

    def test_structured_output(self):
        result = self.run_agent(asks_for(call("Verdict", {"score": 7})), structured_output_model=Verdict)
        self.assertEqual(result.structured_output, Verdict(score=7))

    def test_structured_output_is_insisted_on(self):
        self.run_agent(
            says("seven"), asks_for(call("Verdict", {"score": 7})), structured_output_model=Verdict
        )
        self.assertIsNone(self.router.requests[0]["tool_choice"])
        self.assertIsNotNone(self.router.requests[1]["tool_choice"])

    def test_no_capacity_is_found_inside_what_strands_raises(self):
        with self.assertRaises(Exception) as caught:
            self.run_agent(ProvidersUnavailable("none", 42))
        self.assertEqual(root_rate_limit_error(caught.exception).retry_after, 42)

    def test_why_it_stopped(self):
        def stop(reply):
            return next(e["messageStop"]["stopReason"] for e in _events(reply) if "messageStop" in e)

        self.assertEqual(stop(says("hi")), "end_turn")
        self.assertEqual(stop(asks_for(call("lookup", {}))), "tool_use")
        cut_off = Reply("", [call("lookup", {})], "length", 10, 5)  # its arguments may be too
        self.assertEqual(stop(cut_off), "max_tokens")

    def test_results_come_straight_after_the_calls_they_answer(self):
        chat = to_chat([{"role": "user", "content": [
            {"text": "and hurry"},
            {"toolResult": {"toolUseId": "1", "status": "success", "content": [{"json": {"a": 1}}]}},
        ]}], None)
        self.assertEqual([m["role"] for m in chat], ["tool", "user"])
        self.assertEqual(chat[0]["content"], '{"a": 1}')


if __name__ == "__main__":
    unittest.main()
