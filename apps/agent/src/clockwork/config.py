"""Settings loaded from .env (and real env vars in deployment)."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolved absolutely, not as the relative ".env" pydantic-settings
# defaults to: a relative path is read against the *current working
# directory*, so the app booted fine from apps/agent and died with
# "field required" errors when uvicorn was launched from the repo root.
# The file lives next to the package regardless of where the process
# started, so say that. Real environment variables still win over it,
# which is what deployment uses.
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Postgres connection string. On a deployment this is Supabase's pooler in
    # transaction mode (port 6543); see db.py.
    database_url: str
    groq_api_key: str | None = None
    # Fallback providers. Any one of the three keys is enough to run.
    gemini_api_key: str | None = None
    openrouter_api_key: str | None = None
    # Testing aid: comma-separated providers to treat as rate limited, e.g.
    # "groq", to check that a flow still completes on the others.
    llm_force_429: str = ""

    # Browser origins allowed to call this API, comma-separated. Defaults to
    # the local dev server; a deployment sets it to the frontend's real URL.
    # A trailing slash is tolerated here because the browser never sends one
    # and a copy-pasted "https://clockwork.vercel.app/" would otherwise match
    # nothing and look exactly like CORS being broken.
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    # Optional pattern for origins that change per deploy -- Vercel preview
    # URLs, for instance. Unset means exact origins only.
    allowed_origin_regex: str | None = None

    # The Supabase project whose auth signs users in, e.g.
    # https://abc.supabase.co. The api fetches its public signing keys from
    # there to check access tokens. Unset means every signed-in route is 503.
    supabase_url: str | None = None

    # How many jobs `python -m clockwork.worker` runs at once, at least 2: one
    # lane is kept for jobs a person is waiting for. A job is mostly a wait on
    # a model, so two left the processor idle with work queued. Each lane holds
    # a database session to listen on, so 8 and the pool make 13
    # (docs/measurements.md). Not used where the worker is drained over http.
    worker_lanes: int = 8

    # Shared secret for POST /internal/worker/drain, which pg_cron calls
    # because a serverless deployment has no process to run the worker in.
    # Unset means the endpoint refuses everything rather than running open.
    cron_secret: str | None = None

    # Where errors are reported (reporting.py). Unset means nowhere.
    sentry_dsn: str | None = None
    # The workspace whose owner runs this deployment: it alone may open the
    # ops page, which counts across all of them. Unset means nobody may.
    owner_user_id: str | None = None

    # Cloudflare Turnstile on the public intake form (intake.py). Both, or the
    # form asks for no check.
    turnstile_site_key: str | None = None
    turnstile_secret_key: str | None = None

    # Sending from the freelancer's Gmail (mailbox.py). All four, or the
    # feature is off and approved messages are only recorded.
    google_client_id: str | None = None
    google_client_secret: str | None = None
    # Encrypts Gmail tokens. Comma-separated to rotate: the first encrypts,
    # any of them decrypts.
    token_key: str | None = None
    # Where the web app is served. Google sends people back to it, and the
    # opt-out link in every letter points at it.
    web_url: str | None = None


def parse_origins(raw: str | None) -> list[str]:
    """`"https://a.app/, http://localhost:3000"` -> exact origins, no slashes.

    Kept separate from Settings so it can be tested without constructing one.
    """
    if not raw:
        return []
    return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]


# The required ones come from the environment, which mypy cannot see.
settings = Settings()  # type: ignore[call-arg]
