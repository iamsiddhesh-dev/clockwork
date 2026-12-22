"""Pydantic models as the JSON schemas providers accept, and back again."""

from typing import Any

from pydantic import BaseModel, ValidationError


def function(name: str, description: str, parameters: type[BaseModel]) -> dict[str, Any]:
    """A tool, as chat completions describes one."""
    schema = parameters.model_json_schema()
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": _plain(schema, schema.get("$defs", {})),
        },
    }


def _plain(node: dict, defs: dict) -> dict:
    """Without references, unions or titles, which not every provider reads.

    A field that may be left out may also be null. Groq checks a call against
    the schema before we see it, and gpt-oss writes null for "nothing here".
    """
    if ref := node.get("$ref"):
        # Its docstring is for people reading the code; the field says enough.
        target = {k: v for k, v in defs[ref.rsplit("/", 1)[-1]].items() if k != "description"}
        node = target | {k: v for k, v in node.items() if k != "$ref"}
    if options := node.get("anyOf"):  # `X | None`, the only union in use
        [node] = [
            _nullable({k: v for k, v in node.items() if k != "anyOf"} | option)
            for option in options if option.get("type") != "null"
        ]
    out = {k: v for k, v in node.items() if k not in ("title", "$defs")}
    if "items" in out:
        out["items"] = _plain(out["items"], defs)
    if "properties" in out:
        required = out.get("required", [])
        fields = {name: _plain(field, defs) for name, field in out["properties"].items()}
        out["properties"] = {
            name: field if name in required else _nullable(field) for name, field in fields.items()
        }
    return out


def _nullable(node: dict) -> dict:
    kind = node.get("type")
    return node | {"type": [kind, "null"]} if isinstance(kind, str) else node


def without_nulls(value: Any) -> Any:
    """A null means the field was left out, so its default applies."""
    if isinstance(value, dict):
        return {k: without_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [without_nulls(v) for v in value]
    return value


def problems(exc: ValidationError) -> str:
    """What was wrong, briefly enough to hand back to a model."""
    return "; ".join(
        f"{'.'.join(map(str, error['loc'])) or 'input'}: {error['msg']}"
        for error in exc.errors()[:10]
    )
