"""What a model is told about a tool, and what becomes of what it writes."""

import json
import unittest
from typing import Literal

from pydantic import BaseModel, Field

from clockwork import schemas
from clockwork.ledger import StructuredOutputError, _ask_for
from clockwork.llm import schema
from clockwork.tools import ALL_TOOLS
from clockwork.tools.tool import BadArguments, Tool
from tests.scripted import ScriptedModel, asks_for, call, says


def book(room: str, nights: int, kind: Literal["single", "double"] = "single") -> dict:
    """Book a room, and
    hold it.

    Args:
        room: Which one, e.g. "blue": the
            name on the door.
        nights: How long.
        kind: Its size.
    """
    return {"room": room, "nights": nights, "kind": kind}


class TestTool(unittest.TestCase):
    def test_the_model_is_told_what_the_function_says(self):
        self.assertEqual(Tool(book).spec, {"type": "function", "function": {
            "name": "book",
            "description": "Book a room, and hold it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "room": {
                        "type": "string",
                        "description": 'Which one, e.g. "blue": the name on the door.',
                    },
                    "nights": {"type": "integer", "description": "How long."},
                    "kind": {"type": ["string", "null"], "enum": ["single", "double"],
                             "default": "single", "description": "Its size."},
                },
                "required": ["room", "nights"],
            },
        }})

    def test_every_argument_must_be_described(self):
        def undescribed(thing: str) -> dict:
            """Do it."""
            return {}

        with self.assertRaises(TypeError):
            Tool(undescribed)

    def test_what_a_model_writes_becomes_arguments(self):
        tool = Tool(book)
        self.assertEqual(tool('{"room": "blue", "nights": "2", "kind": null, "extra": 1}'),
                         {"room": "blue", "nights": 2, "kind": "single"})
        for written, why in (
            ('{"nights": 2}', "room: Field required"),
            ('{"room": "blue", "nights": "two"}', "nights:"),
            ('{"room": "blue", "nights": 2, "kind": "suite"}', "kind:"),
            ('{"room": "bl', "not valid JSON"),
            ("[]", "input:"),
        ):
            with self.subTest(written), self.assertRaisesRegex(BadArguments, why):
                tool(written)

    def test_the_real_ones(self):
        self.assertEqual(len(ALL_TOOLS), 12)
        for name, tool in ALL_TOOLS.items():
            with self.subTest(name):
                self.assertEqual(tool.spec["function"]["name"], name)
                self.assertNotIn("Args:", tool.spec["function"]["description"])


class TestSchema(unittest.TestCase):
    def test_nothing_a_provider_cannot_read(self):
        for wanted in (schemas.QuoteDraft, schemas.BatchFitScores, schemas.LeadScore,
                       schemas.ImportedProfile, schemas.ExtractedRequirements):
            with self.subTest(wanted.__name__):
                written = json.dumps(schema.function("x", "y", wanted))
                for word in ("$ref", "$defs", "anyOf"):
                    self.assertNotIn(word, written)

    def test_a_field_called_title_is_kept(self):
        made = schema.function("x", "y", schemas.ImportedProfile)["function"]["parameters"]
        self.assertEqual(made["properties"]["title"]["type"], ["string", "null"])
        self.assertNotIn("title", made)


class Verdict(BaseModel):
    """A verdict."""

    score: int
    notes: list[str] = Field(default_factory=list)


class TestStructuredOutput(unittest.TestCase):
    def ask(self, *replies):
        self.model, self.replies = ScriptedModel(*replies), []
        hello = [{"role": "user", "content": "hello"}]
        return _ask_for(Verdict, self.model, hello, self.replies).structured_output

    def test_it_is_insisted_on(self):
        self.assertEqual(self.ask(asks_for(call("Verdict", {"score": 7, "notes": None}))),
                         Verdict(score=7))
        [request] = self.model.requests
        self.assertEqual(request["tool_choice"]["function"]["name"], "Verdict")

    def test_written_out_instead_of_called_it_still_counts(self):
        self.assertEqual(self.ask(says('{"score": 7}')), Verdict(score=7))

    def test_one_that_does_not_fit_is_sent_back_once_with_the_reason(self):
        self.assertEqual(
            self.ask(asks_for(call("Verdict", {})), asks_for(call("Verdict", {"score": 7}))),
            Verdict(score=7),
        )
        self.assertIn("score: Field required", self.model.requests[1]["messages"][-1]["content"])
        self.assertEqual(len(self.replies), 2, "both were paid for")

    def test_twice_is_a_failure(self):
        with self.assertRaisesRegex(StructuredOutputError, "not valid JSON"):
            self.ask(asks_for(call("Verdict", {})), says("seven"))
        self.assertEqual(len(self.replies), 2)


if __name__ == "__main__":
    unittest.main()
