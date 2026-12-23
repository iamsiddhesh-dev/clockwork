"""Stands in for the model providers and for Supabase's sign-in, for load tests.

    uvicorn fake:app --app-dir scripts/load --port 9000

`/<provider>/chat/completions` answers as a chat completions endpoint does,
after `LATENCY_MS`, give or take a quarter. It makes the calls a run makes for
a client's reply: read the conversation, score the lead, draft an answer. It
judges nothing, so it measures the app and never the model.

`/auth/v1/.well-known/jwks.json` publishes a key made at start, and `/targets`
hands out tokens signed with it. Only the load stack trusts that key: its api
has this service as its `SUPABASE_URL` (compose.load.yaml).
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import time
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI, Request

LATENCY_SECONDS = float(os.environ.get("LATENCY_MS", "1200")) / 1000
#: Where the api reaches this service. Its tokens name it as their issuer.
PUBLIC_URL = os.environ.get("FAKE_URL", "http://fake:9000")

_KID = "load-key"
_private = ec.generate_private_key(ec.SECP256R1())
_targets: list[dict] = []
_served = {"requests": 0, "input_tokens": 0, "output_tokens": 0}

app = FastAPI()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/auth/v1/.well-known/jwks.json")
def jwks() -> dict:
    public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(_private.public_key()))
    return {"keys": [public | {"kid": _KID, "alg": "ES256"}]}


def _token(user_id: str, anonymous: bool = False) -> str:
    now = int(time.time())
    claims = {
        "sub": user_id, "aud": "authenticated", "role": "authenticated",
        "is_anonymous": anonymous,
        "iss": f"{PUBLIC_URL}/auth/v1", "iat": now, "exp": now + 3600,
    }
    return jwt.encode(claims, _private, algorithm="ES256", headers={"kid": _KID})


@app.put("/targets")
def put_targets(targets: list[dict]) -> dict:
    """The workspaces seed.py made, each `{user_id, threads}`, and
    `anonymous` for one that signs in as the demo does."""
    _targets[:] = targets
    return {"workspaces": len(_targets)}


@app.get("/targets")
def get_targets() -> list[dict]:
    return [
        target | {"token": _token(target["user_id"], target.get("anonymous", False))}
        for target in _targets
    ]


@app.get("/stats")
def stats() -> dict:
    return _served


@app.post("/{provider}/chat/completions")
async def completions(provider: str, request: Request) -> dict:
    body = await request.json()
    await asyncio.sleep(LATENCY_SECONDS * random.uniform(0.75, 1.25))
    message = _reply(body)
    used = {
        "prompt_tokens": len(json.dumps(body["messages"])) // 4,
        "completion_tokens": len(json.dumps(message)) // 4,
    }
    _served["requests"] += 1
    _served["input_tokens"] += used["prompt_tokens"]
    _served["output_tokens"] += used["completion_tokens"]
    finish = "tool_calls" if message.get("tool_calls") else "stop"
    return {"choices": [{"message": message, "finish_reason": finish}], "usage": used}


def _call(name: str, arguments: dict, step: int) -> dict:
    function = {"name": name, "arguments": json.dumps(arguments)}
    call = {"id": f"call_{step}_{name}", "type": "function", "function": function}
    return {"role": "assistant", "tool_calls": [call]}


def _reply(body: dict) -> dict:
    tools = {t["function"]["name"]: t["function"] for t in body.get("tools") or []}
    choice = body.get("tool_choice")
    if isinstance(choice, dict):  # a question whose answer has a schema
        name = choice["function"]["name"]
        return _call(name, _filled(tools[name]["parameters"]), 0)
    if tools and choice != "none":
        step = sum(m["role"] == "assistant" for m in body["messages"])
        asked = next(m["content"] for m in body["messages"] if m["role"] == "user")
        plan = _plan(asked, tools)
        if step < len(plan):
            return _call(*plan[step], step)
        return {"role": "assistant", "content": "Scored the lead and drafted a reply."}
    return {
        "role": "assistant",
        "content": "Thanks for getting back to me. Monday works, and I will send the plan first.",
    }


def _plan(asked: str, tools: dict) -> list[tuple[str, dict]]:
    """The calls for the conversation the prompt names."""
    ids = dict(re.findall(r"\b(thread|deal) ([0-9a-f-]{36})", asked))
    wanted = [("get_thread", "thread"), ("qualify_lead", "deal"), ("draft_reply", "thread")]
    return [
        (name, {f"{kind}_id": ids[kind]}) for name, kind in wanted if name in tools and kind in ids
    ]


def _filled(schema: dict) -> Any:
    """The least that fits a schema: the first choice, one item, short words."""
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = kind[0]
    if kind == "object":
        return {
            name: _filled(schema["properties"][name]) for name in schema.get("required", [])
        }
    if kind == "array":
        return [_filled(schema["items"])]
    return {"string": "ok", "integer": 1, "number": 1, "boolean": False}.get(kind)
