"""Writes a client can safely send twice.

A client that gets no answer to a write cannot tell whether it happened. With
an `Idempotency-Key` header it may simply send it again: the first request to
finish does the work, and every other one with that key gets the same answer.

    @app.post("/things/{id}/close")
    def close(id: str, once: Once = Depends(once), user_id: str = Depends(...)):
        def act(conn):
            ...
            return {"status": "closed"}
        return once.do(act)

The key is claimed, the work done and the answer saved in one transaction.
So there is no "in progress" state to get stuck in: a request that fails or
dies takes its key with it, and a duplicate that arrives while the first is
still running waits on the key's unique index, then finds either the answer
or a free key. This only works for a route that is a single transaction. One
that calls a model or the network must queue a job and answer 202, which is
one. See docs/adr/0009-idempotent-writes.md.

Only successes are remembered. An error wrote nothing, so trying again is
right, and may by then get a different answer.
"""

import hashlib
from typing import Any, Callable

from fastapi import Depends, Header, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from .auth import get_current_user_id
from .db import Conn, transaction
from .repo import idempotency

MAX_KEY_LENGTH = 200
#: Set on an answer that was remembered rather than worked out.
REPLAYED = "Idempotency-Replayed"


class Once:
    def __init__(self, user_id: str, key: str | None, request: str):
        self.user_id = user_id
        self.key = key
        self.request = request

    def do(self, act: Callable[[Conn], Any], *, status_code: int = 200) -> JSONResponse:
        """Run `act` in a transaction and answer with what it returns, or
        with what it returned the last time this key was used."""
        with transaction() as conn:
            if self.key is None:
                body = jsonable_encoder(act(conn))
            elif idempotency.claim(conn, user_id=self.user_id, key=self.key, request=self.request):
                body = jsonable_encoder(act(conn))
                idempotency.save(
                    conn, user_id=self.user_id, key=self.key, status_code=status_code, response=body
                )
            else:
                return self._remembered(conn)
        return JSONResponse(body, status_code)

    def _remembered(self, conn: Conn) -> JSONResponse:
        saved = idempotency.answer(conn, user_id=self.user_id, key=self.key or "")
        if saved["request"] != self.request:
            raise HTTPException(422, "This Idempotency-Key was already used for a different request")
        return JSONResponse(saved["response"], saved["status_code"], {REPLAYED: "true"})


async def once(
    request: Request,
    idempotency_key: str | None = Header(default=None),
    user_id: str = Depends(get_current_user_id),
) -> Once:
    if idempotency_key is not None and not 1 <= len(idempotency_key) <= MAX_KEY_LENGTH:
        raise HTTPException(400, f"Idempotency-Key must be 1 to {MAX_KEY_LENGTH} characters")
    asked = f"{request.method} {request.url.path}\n".encode() + await request.body()
    return Once(user_id, idempotency_key, hashlib.sha256(asked).hexdigest())
