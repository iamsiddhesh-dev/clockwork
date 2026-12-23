"""One JSON object per line on stdout, carrying whatever ids are in hand.

`request_id` names an http request, `job_id` a queued job and `run_id` the run
a person follows. A job keeps the request_id of the request that queued it
(runs.queue_run), so one search finds a click and everything it set off. See
docs/adr/0017-logs-errors-and-the-ops-page.md.

The words of a message may appear in these lines, inside an exception's text:
they stay with the host. What leaves for Sentry is cut down first
(reporting.py).

The entry points call `setup` (app.py, and the worker's `main`). Importing the
package does not, so tests and scripts keep the plain default.
"""

import json
import logging
import sys
import time
from datetime import datetime, timezone
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import reporting
from .context import current_ids, request_context

logger = logging.getLogger("clockwork.http")

#: What every LogRecord carries. Anything else was passed in `extra`.
_OF_EVERY_RECORD = frozenset(vars(logging.makeLogRecord({}))) | {
    "message", "asctime", "taskName",
    # uvicorn's: the message again, with terminal colours.
    "color_message",
}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
            **current_ids(),
            **{k: v for k, v in vars(record).items() if k not in _OF_EVERY_RECORD},
        }
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        return json.dumps(line, default=str)


def setup() -> None:
    """Send every logger's lines to stdout as JSON. Calling it again changes
    nothing."""
    root = logging.getLogger()
    if any(isinstance(h.formatter, JsonFormatter) for h in root.handlers):
        return
    # stdout: a host may file everything on stderr as an error.
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    # uvicorn gives its loggers handlers of their own, and writes an access
    # line with the raw path, which `RequestLog` replaces.
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").disabled = True
    # A line per request made, with its url, which may carry an address.
    logging.getLogger("httpx").setLevel(logging.WARNING)


class RequestLog:
    """Names each request, and writes one line when it is over.

    The line has the route's template and not the path: a path holds ids, and
    an opt-out link's holds the secret that opens it. Plain ASGI, so that the
    request's id is in the context the route and its threads copy.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid4().hex[:16]
        status = 500
        started = time.monotonic()

        async def send_named(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                named = (b"x-request-id", request_id.encode())
                message = {**message, "headers": [*message.get("headers", []), named]}
            await send(message)

        with request_context(request_id):
            try:
                await self.app(scope, receive, send_named)
            except Exception:
                logger.exception("the request failed")
                raise
            finally:
                logger.info(
                    "request",
                    extra={
                        "method": scope["method"],
                        "route": getattr(scope.get("route"), "path", "unmatched"),
                        "status": status,
                        "ms": round((time.monotonic() - started) * 1000, 1),
                    },
                )
                await reporting.send_waiting()
