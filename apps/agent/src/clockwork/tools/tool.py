"""A function as a tool a model can call.

The function stays an ordinary one. Its signature gives the arguments, its
docstring the descriptions: everything before `Args:` says what the tool does,
and each line under it describes an argument. The model reads both, so they
are part of the prompt.
"""

import inspect
import json
import re
from collections.abc import Callable
from typing import Any, get_type_hints

from pydantic import BaseModel, Field, ValidationError, create_model

from ..llm import schema


class BadArguments(ValueError):
    """The model's arguments do not fit the tool."""


class Tool:
    def __init__(self, fn: Callable[..., dict]):
        self.name = fn.__name__
        self._fn = fn
        description, args = _read_docstring(fn)
        hints = get_type_hints(fn)
        fields: dict[str, Any] = {}
        for name, parameter in inspect.signature(fn).parameters.items():
            if name not in args:
                raise TypeError(f"{self.name}: say what {name!r} is under Args:")
            required = parameter.default is inspect.Parameter.empty
            fields[name] = (
                hints[name], Field(... if required else parameter.default, description=args[name])
            )
        self._arguments: type[BaseModel] = create_model(self.name, **fields)
        self.spec = schema.function(self.name, description, self._arguments)

    def __call__(self, arguments: str) -> dict:
        """Run it with the arguments a model wrote, as JSON."""
        try:
            given = self._arguments.model_validate(schema.without_nulls(json.loads(arguments)))
        except ValidationError as exc:
            raise BadArguments(schema.problems(exc)) from None
        except ValueError as exc:
            raise BadArguments(f"the arguments are not valid JSON: {exc}") from None
        return self._fn(**{name: getattr(given, name) for name in type(given).model_fields})


def _read_docstring(fn: Callable) -> tuple[str, dict[str, str]]:
    description, _, listed = (inspect.getdoc(fn) or "").partition("\nArgs:\n")
    args: dict[str, str] = {}
    name = None
    for line in listed.splitlines():
        if found := re.match(r" {4}(\w+): (.*)", line):
            name = found[1]
            args[name] = found[2]
        elif name and line.strip():
            args[name] += " " + line.strip()
    return " ".join(description.split()), args
