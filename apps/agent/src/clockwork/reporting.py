"""Errors to Sentry: where the code broke, and not what it was holding.

What this app handles is clients' messages, some read from Gmail, and an
exception's text can quote them: a provider's refusal repeats the prompt, a
validation error the value, postgres the row. So an event is rebuilt from an
allowlist: the exception types, the stack without its variables, the log
message as written in the code without its arguments, and the request, run and
job ids. The words stay with us: a job that gave up keeps them in
job.last_error, and the rest are in the host's log, which keeps them only
briefly (about an hour on Vercel's free plan).

Off without SENTRY_DSN. What is reported is what the code logs as an error and
what crashes it: no framework integration, so no request is read at all. No
traces, sessions or breadcrumbs.
See docs/adr/0017-logs-errors-and-the-ops-page.md.
"""

import asyncio
import logging
import os
import threading
from typing import TYPE_CHECKING, Any

import sentry_sdk
from sentry_sdk.integrations.atexit import AtexitIntegration
from sentry_sdk.integrations.dedupe import DedupeIntegration
from sentry_sdk.integrations.excepthook import ExcepthookIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.threading import ThreadingIntegration

from .config import settings
from .context import current_ids

if TYPE_CHECKING:
    from sentry_sdk._types import Event, Hint

#: How long a request that reported an error waits for it to be sent.
FLUSH_SECONDS = 2.0

#: Copied as they are. Everything else in an event is dropped.
_KEPT = (
    "event_id", "timestamp", "level", "platform", "logger", "release", "environment",
    "server_name", "sdk",
)
_FRAME = (
    "filename", "abs_path", "module", "function", "lineno", "in_app",
    "pre_context", "context_line", "post_context",
)

#: Set when an event is on its way, until someone has waited for it.
_waiting = threading.Event()


def _exception(value: dict) -> dict:
    frames = (value.get("stacktrace") or {}).get("frames") or []
    return {
        "type": value.get("type"),
        "module": value.get("module"),
        "mechanism": {
            k: v for k, v in (value.get("mechanism") or {}).items() if k in ("type", "handled")
        },
        "stacktrace": {"frames": [{k: f[k] for k in _FRAME if k in f} for f in frames]},
    }


def scrub(event: "Event", hint: "Hint") -> "Event":
    """The event to send, made only of what is listed here."""
    out: dict[str, Any] = {k: v for k, v in event.items() if k in _KEPT}
    if values := (event.get("exception") or {}).get("values"):
        out["exception"] = {"values": [_exception(v) for v in values]}
    record = hint.get("log_record")
    # The message as written in the code, never with its arguments put in.
    if record is not None and isinstance(record.msg, str):
        out["logentry"] = {"message": record.msg}
    out["tags"] = current_ids()
    _waiting.set()
    return out  # type: ignore[return-value]


def setup(component: str, **options: Any) -> None:
    """Start reporting errors, if a DSN is configured. `options` go to the SDK
    on top of these, for tests."""
    if not settings.sentry_dsn:
        return
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        server_name=component,
        environment=os.environ.get("VERCEL_ENV", "local"),
        release=os.environ.get("VERCEL_GIT_COMMIT_SHA"),
        before_send=scrub,
        default_integrations=False,
        auto_enabling_integrations=False,
        integrations=[
            # A route that raises is logged by logs.RequestLog, with its ids.
            LoggingIntegration(level=None, event_level=logging.ERROR, breadcrumb_level=None),
            DedupeIntegration(),
            ExcepthookIntegration(),
            ThreadingIntegration(),
            AtexitIntegration(),
        ],
        # `scrub` drops all of these; not collecting them is the second lock.
        data_collection={"user_info": False, "http_bodies": [], "stack_frame_variables": False},
        max_request_body_size="never",
        max_breadcrumbs=0,
        auto_session_tracking=False,
        send_client_reports=False,
        **options,
    )


async def send_waiting() -> None:
    """Wait for an error reported during this request to leave. A serverless
    instance is frozen once it has answered, with anything unsent in it."""
    if _waiting.is_set():
        _waiting.clear()
        await asyncio.to_thread(sentry_sdk.flush, FLUSH_SECONDS)
