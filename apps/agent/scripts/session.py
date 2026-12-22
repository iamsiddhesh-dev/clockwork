"""Signing in from the scripts.

`local_headers` is for scripts that run the app in this process: it makes a
throwaway key, tells the app to trust it, and signs a token with it. Nothing
outside this process accepts that token.

`anonymous_sign_in` is for scripts that call a running api: it signs in
anonymously with the Supabase project in .env (anonymous sign-ins must be on)
and returns a real access token. `CLOCKWORK_TOKEN` in the environment is used
instead when it is set.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from dotenv import dotenv_values

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"

_KID = "local-script-key"
_private = ec.generate_private_key(ec.SECP256R1())


def local_headers(user_id: str) -> dict:
    from clockwork import auth  # needs PYTHONPATH=src, as the in-process scripts have
    from clockwork.config import settings

    if not settings.supabase_url:
        settings.supabase_url = "https://local.invalid"
    public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(_private.public_key()))
    auth.keys.use({"keys": [public | {"kid": _KID, "alg": "ES256"}]})
    now = int(time.time())
    token = jwt.encode(
        {
            "sub": user_id, "aud": "authenticated", "role": "authenticated",
            "iss": auth._auth_url(), "iat": now, "exp": now + 3600,
            "session_id": str(uuid.uuid4()),
        },
        _private, algorithm="ES256", headers={"kid": _KID},
    )
    return {"Authorization": f"Bearer {token}"}


def wait_for_run(client: httpx.Client, response: httpx.Response, *, seconds: float = 300) -> dict:
    """The finished run behind a 202, asking a running api until it is done."""
    response.raise_for_status()
    path = f"/runs/{response.json()['run_id']}"
    deadline = time.monotonic() + seconds
    while True:
        run = client.get(path).json()
        if run["status"] != "running" or time.monotonic() > deadline:
            return run
        time.sleep(1)


def anonymous_sign_in() -> tuple[str, str]:
    """(user id, access token)."""
    token = os.environ.get("CLOCKWORK_TOKEN")
    if token:
        claims = jwt.decode(token, options={"verify_signature": False})
        return claims["sub"], token
    env = {**dotenv_values(ENV_FILE), **os.environ}
    url, key = env.get("SUPABASE_URL"), env.get("SUPABASE_ANON_KEY")
    if not url or not key:
        raise SystemExit("set SUPABASE_URL and SUPABASE_ANON_KEY, or CLOCKWORK_TOKEN")
    res = httpx.post(
        url.rstrip("/") + "/auth/v1/signup",
        headers={"apikey": key, "Content-Type": "application/json"},
        json={},
        timeout=20,
    )
    if res.status_code != 200:
        raise SystemExit(f"anonymous sign-in failed: {res.status_code} {res.text[:200]}")
    body = res.json()
    return body["user"]["id"], body["access_token"]
