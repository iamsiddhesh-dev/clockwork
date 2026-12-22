"""What a run set off by a client's words may do.

A client writes the message and the model reads it, so a message can ask the
model for things. Such a run is given only what answering needs, and only on
the conversation the message is on: it cannot read another client's thread,
price another deal, raise an invoice, record a message as sent or received,
or schedule work. What it drafts still waits for a person to approve it.

The limit is here and in loop.py, not in the prompt: a tool that was not given
is "no tool called that", whatever the model was talked into.
"""

import json
from collections.abc import Mapping

from ..context import current_user_id
from ..db import connection
from ..ids import clean_id
from ..repo import deals
from .tool import Tool

#: draft_reply and draft_quote only write an approval card.
ALLOWED = ("get_thread", "extract_requirements", "qualify_lead", "draft_reply", "draft_quote")


class OutOfBounds(ValueError):
    """The call reaches past the conversation this run is about."""

    def __init__(self) -> None:
        super().__init__("this run may only work on the conversation the message is on")


class _OnThread(Tool):
    """A tool that refuses ids belonging to anything but this conversation."""

    def __init__(self, tool: Tool, thread_id: str):
        self.name, self.spec = tool.name, tool.spec
        self._tool = tool
        self._thread_id = thread_id

    def __call__(self, arguments: str) -> dict:
        try:
            given = json.loads(arguments)
        except ValueError:
            given = None
        if isinstance(given, dict):
            self._check(given)
        return self._tool(arguments)

    def _check(self, given: dict) -> None:
        if "thread_id" in given and clean_id(str(given["thread_id"])) != self._thread_id:
            raise OutOfBounds
        if "deal_id" in given:
            with connection() as conn:
                deal_id = deals.for_thread(conn, self._thread_id, user_id=current_user_id())
            if clean_id(str(given["deal_id"])) != deal_id:
                raise OutOfBounds


def for_thread(tools: Mapping[str, Tool], thread_id: str) -> dict[str, Tool]:
    return {name: _OnThread(tools[name], thread_id) for name in ALLOWED}
