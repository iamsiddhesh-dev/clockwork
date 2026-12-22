"""Access token checks. Every way a token can be wrong is a 401.

No database: these call `auth.verify` and `auth.current_caller` directly.
"""

import base64
import hashlib
import hmac
import json
import time
import unittest
import uuid
from unittest.mock import patch

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException

from clockwork import auth
from tests import tokens

USER = str(uuid.uuid4())


def b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


class VerifyTest(unittest.TestCase):
    def setUp(self):
        tokens.install()
        self.addCleanup(auth.keys.reset)

    def refused(self, token: str) -> None:
        with self.assertRaises(HTTPException) as caught:
            auth.verify(token)
        self.assertEqual(caught.exception.status_code, 401)

    def test_a_good_token_names_its_user(self):
        caller = auth.verify(tokens.mint(USER, email="dana@example.com"))
        self.assertEqual(caller, auth.Caller(USER, "dana@example.com", False))

    def test_an_anonymous_token_has_no_email(self):
        caller = auth.verify(tokens.mint(USER, anonymous=True))
        self.assertEqual(caller, auth.Caller(USER, None, True))

    def test_uppercase_ids_come_back_in_one_form(self):
        self.assertEqual(auth.verify(tokens.mint(USER.upper())).user_id, USER)

    def test_expired(self):
        past = int(time.time()) - 3600
        self.refused(tokens.mint(USER, iat=past - 3600, exp=past))

    def test_expiry_within_the_leeway_still_passes(self):
        self.assertEqual(auth.verify(tokens.mint(USER, exp=int(time.time()) - 5)).user_id, USER)

    def test_signed_by_another_key(self):
        self.refused(tokens.mint(USER, key=ec.generate_private_key(ec.SECP256R1())))

    def test_a_changed_body_breaks_the_signature(self):
        header, _, signature = tokens.mint(USER).split(".")
        other = jwt.decode(tokens.mint(str(uuid.uuid4())), options={"verify_signature": False})
        self.refused(f"{header}.{b64(other)}.{signature}")

    def test_no_signature(self):
        body = jwt.decode(tokens.mint(USER), options={"verify_signature": False})
        self.refused(f"{b64({'alg': 'none', 'typ': 'JWT', 'kid': tokens.KID})}.{b64(body)}.")

    def test_the_public_key_used_as_an_hmac_secret(self):
        """The classic algorithm swap: sign HS256 with the published key."""
        public = json.dumps(tokens.JWKS["keys"][0]).encode()
        body = jwt.decode(tokens.mint(USER), options={"verify_signature": False})
        header = b64({"alg": "HS256", "typ": "JWT", "kid": tokens.KID})
        signing_input = f"{header}.{b64(body)}"
        mac = hmac.new(public, signing_input.encode(), hashlib.sha256).digest()
        self.refused(f"{signing_input}.{base64.urlsafe_b64encode(mac).rstrip(b'=').decode()}")

    def test_wrong_audience(self):
        self.refused(tokens.mint(USER, aud="someone-else"))

    def test_another_projects_issuer(self):
        self.refused(tokens.mint(USER, iss="https://other.supabase.co/auth/v1"))

    def test_missing_claims(self):
        for claim in ("exp", "sub", "aud", "iss"):
            with self.subTest(claim=claim):
                self.refused(tokens.mint(USER, **{claim: None}))

    def test_the_anon_key_is_not_a_user(self):
        """Supabase's anon key is a token too, with role anon."""
        self.refused(tokens.mint(USER, role="anon"))

    def test_service_role_is_not_a_user(self):
        self.refused(tokens.mint(USER, role="service_role"))

    def test_a_subject_that_is_not_an_id(self):
        for sub in ("", "admin", "../../x", "' or 1=1 --"):
            with self.subTest(sub=sub):
                self.refused(tokens.mint(sub))

    def test_unknown_key_id(self):
        self.refused(tokens.mint(USER, headers={"kid": "not-ours"}))

    def test_garbage(self):
        for token in ("", "x", "a.b.c", "Bearer x"):
            with self.subTest(token=token):
                self.refused(token)


class HeaderTest(unittest.TestCase):
    def setUp(self):
        tokens.install()
        self.addCleanup(auth.keys.reset)

    def test_needs_a_bearer_token(self):
        good = tokens.mint(USER)
        for header in (None, "", good, f"Basic {good}", "Bearer ", "Bearer  "):
            with self.subTest(header=header):
                with self.assertRaises(HTTPException) as caught:
                    auth.current_caller(header)
                self.assertEqual(caught.exception.status_code, 401)

    def test_scheme_is_case_insensitive(self):
        self.assertEqual(auth.current_caller(f"bearer {tokens.mint(USER)}").user_id, USER)


class KeyFetchTest(unittest.TestCase):
    """Keys come from the project's jwks, fetched once and kept."""

    def setUp(self):
        auth.keys.reset()
        self.addCleanup(auth.keys.reset)

    def test_fetched_once_for_many_tokens(self):
        with patch.object(auth._Keys, "_fetch", return_value=tokens.JWKS) as fetch:
            for _ in range(5):
                auth.verify(tokens.mint(USER))
        self.assertEqual(fetch.call_count, 1)

    def test_made_up_key_ids_do_not_each_cost_a_fetch(self):
        with patch.object(auth._Keys, "_fetch", return_value=tokens.JWKS) as fetch:
            auth.verify(tokens.mint(USER))
            for n in range(20):
                with self.assertRaises(HTTPException):
                    auth.verify(tokens.mint(USER, headers={"kid": f"made-up-{n}"}))
        self.assertEqual(fetch.call_count, 1)

    def test_a_server_that_has_just_started_fetches_the_keys(self):
        """time.monotonic() counts from boot on linux, so soon after one it is
        smaller than the pause between two fetches."""
        with patch.object(auth._Keys, "_fetch", return_value=tokens.JWKS), \
                patch.object(auth.time, "monotonic", return_value=5.0):
            self.assertEqual(auth.verify(tokens.mint(USER)).user_id, USER)

    def test_a_new_key_is_picked_up_after_the_wait(self):
        """Supabase rotates keys. A token signed by one we have not seen makes
        us fetch again, once the last fetch is old enough."""
        with patch.object(auth._Keys, "_fetch", return_value={"keys": []}) as fetch:
            with self.assertRaises(HTTPException):
                auth.verify(tokens.mint(USER))
            fetch.return_value = tokens.JWKS
            with patch.object(auth.time, "monotonic", return_value=time.monotonic() + 61):
                self.assertEqual(auth.verify(tokens.mint(USER)).user_id, USER)
        self.assertEqual(fetch.call_count, 2)

    def test_keys_for_other_algorithms_are_ignored(self):
        hmac_key = {"kty": "oct", "k": "c2VjcmV0", "kid": tokens.KID, "alg": "HS256"}
        with patch.object(auth._Keys, "_fetch", return_value={"keys": [hmac_key]}):
            with self.assertRaises(HTTPException):
                auth.verify(tokens.mint(USER))

    def test_sign_in_down_is_503_not_401(self):
        """A 401 makes the web app sign the person out; an outage should not."""
        with patch.object(auth.httpx, "get", side_effect=httpx.ConnectError("down")):
            with self.assertRaises(HTTPException) as caught:
                auth.verify(tokens.mint(USER))
        self.assertEqual(caught.exception.status_code, 503)

    def test_not_configured_is_503(self):
        with patch.object(auth.settings, "supabase_url", None):
            with self.assertRaises(HTTPException) as caught:
                auth.verify(tokens.mint(USER))
        self.assertEqual(caught.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
