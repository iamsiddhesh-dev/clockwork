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
"""

import os

DB_TESTS = os.environ.get("DB_TESTS") == "1"

# Both from compose.yaml: throwaway values that only the local stack accepts.
LOCAL_DATABASE_URL = "postgresql://postgres:postgres@localhost:54322/postgres"
LOCAL_SUPABASE_URL = "http://localhost:54321"
LOCAL_SERVICE_KEY = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJyb2xlIjoic2VydmljZV9yb2xlIiwiaXNzIjoibG9jYWwiLCJleHAiOjQxMDI0NDQ4MDB9."
    "a8S6QxJ7SGwvGIvss1azLaCK86A7020V-XWROcLfavk"
)

os.environ.update(
    {
        "SUPABASE_URL": LOCAL_SUPABASE_URL if DB_TESTS else "https://tests.invalid",
        "SUPABASE_ANON_KEY": "test-anon-key",
        "SUPABASE_SERVICE_ROLE_KEY": LOCAL_SERVICE_KEY if DB_TESTS else "test-service-role-key",
        "DATABASE_URL": LOCAL_DATABASE_URL if DB_TESTS else "postgresql://tests.invalid/none",
        "GROQ_API_KEY": "test-groq-key",
    }
)
