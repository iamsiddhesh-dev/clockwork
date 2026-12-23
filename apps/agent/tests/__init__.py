"""Test bootstrap.

Placeholder credentials are set here, before anything under `clockwork`
is imported, for two reasons:

1. `config.py` builds its `Settings` at import time, so a module that
   merely wants to test arithmetic still needs the variables to exist.
2. Environment variables take precedence over `.env` in
   pydantic-settings, so these deliberately *shadow* the developer's real
   credentials. A test run therefore cannot reach the real database even
   by accident -- which matters, because the same machine that runs these
   tests is the one with a live Supabase project in `.env`.

The unit tests are pure: arithmetic, parsing, classification. They open no
socket and no database connection.

`tests/integration` is the exception. With `DB_TESTS=1` the variables point
at the local compose stack instead, and those tests run; without it they are
skipped. The addresses are fixed to localhost here rather than read from the
environment, so there is no setting that aims them at a real project.
`TEST_DATABASE` only names another database on that same server, so parts of
the suite can run side by side on copies of it.
"""

import os
import re

DB_TESTS = os.environ.get("DB_TESTS") == "1"

# From compose.yaml: throwaway values that only the local stack accepts.
_DATABASE = os.environ.get("TEST_DATABASE", "postgres")
if not re.fullmatch(r"[a-z0-9_]+", _DATABASE):
    raise RuntimeError("TEST_DATABASE must be a plain database name")
LOCAL_DATABASE_URL = f"postgresql://postgres:postgres@localhost:54322/{_DATABASE}"

# Issuer of the tokens tests/tokens.py signs. Not a real project: the keys
# are installed by the tests, never fetched.
SUPABASE_URL = "https://auth.tests.invalid"

os.environ.update(
    {
        "DATABASE_URL": LOCAL_DATABASE_URL if DB_TESTS else "postgresql://tests.invalid/none",
        "GROQ_API_KEY": "test-groq-key",
        "SUPABASE_URL": SUPABASE_URL,
        # Off unless a test turns it on, whatever .env says.
        "TURNSTILE_SITE_KEY": "",
        "TURNSTILE_SECRET_KEY": "",
    }
)
