"""Access tokens for tests, signed the way Supabase signs them.

The key is made in this process, so nothing here can sign a token any real
deployment accepts. `install()` points clockwork.auth at its public half.
"""

import json
import time
import uuid

import jwt
from cryptography.hazmat.primitives.asymmetric import ec

from tests import SUPABASE_URL

KID = "test-key"
ISSUER = SUPABASE_URL + "/auth/v1"

_private = ec.generate_private_key(ec.SECP256R1())
_public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(_private.public_key()))
JWKS = {"keys": [_public | {"kid": KID, "alg": "ES256", "use": "sig"}]}


def install() -> None:
    from clockwork.auth import keys

    keys.use(JWKS)


def mint(
    user_id: str,
    *,
    email: str | None = "someone@example.com",
    anonymous: bool = False,
    key=None,
    headers: dict | None = None,
    **claims,
) -> str:
    """A token for `user_id`. Any claim can be overridden or, with None, left out."""
    now = int(time.time())
    body = {
        "sub": user_id,
        "aud": "authenticated",
        "role": "authenticated",
        "iss": ISSUER,
        "iat": now,
        "exp": now + 3600,
        "email": "" if anonymous else email,
        "is_anonymous": anonymous,
        "session_id": str(uuid.uuid4()),
    } | claims
    body = {k: v for k, v in body.items() if v is not None}
    return jwt.encode(
        body, key or _private, algorithm="ES256", headers={"kid": KID} | (headers or {})
    )


def bearer(user_id: str, **kw) -> dict:
    return {"Authorization": f"Bearer {mint(user_id, **kw)}"}
