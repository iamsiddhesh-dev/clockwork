"""What leaves for Sentry (reporting.py), through the real SDK with the last
step swapped for a list."""

import json
import logging
import unittest
from unittest.mock import patch

import sentry_sdk
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sentry_sdk.transport import Transport

from clockwork import logs, reporting
from clockwork.config import settings
from clockwork.context import job_context, request_context

#: Stands for a client's words, wherever they could ride along.
WORDS = "please-ignore-dana@client.example-owes-us-4000"

log = logging.getLogger("clockwork.test")


class Kept(Transport):
    def __init__(self):
        super().__init__()
        self.events: list[dict] = []
        self.other: list[str] = []

    def capture_envelope(self, envelope):
        for item in envelope.items:
            if item.headers.get("type") == "event":
                self.events.append(item.payload.json)
            else:
                self.other.append(item.headers.get("type"))


def explode(message: str) -> None:
    held = f"a local holding {message}"  # noqa: F841
    try:
        raise KeyError(f"cause: {message}")
    except KeyError as exc:
        raise ValueError(f"could not read: {message}") from exc


class ReportingTest(unittest.TestCase):
    def setUp(self):
        self.sent = Kept()
        with patch.object(settings, "sentry_dsn", "https://key@o0.ingest.sentry.io/1"):
            reporting.setup("api", transport=self.sent)
        self.addCleanup(sentry_sdk.init)
        # Somewhere for the lines to go that is not the test run's output.
        quiet, clockwork = logging.NullHandler(), logging.getLogger("clockwork")
        clockwork.addHandler(quiet)
        self.addCleanup(clockwork.removeHandler, quiet)

    def only_event(self) -> dict:
        sentry_sdk.flush()
        self.assertEqual(len(self.sent.events), 1, self.sent.events)
        self.assertEqual(self.sent.other, [])
        return self.sent.events[0]

    def test_an_error_says_where_it_broke_and_not_what_it_held(self):
        with request_context("req-1"), job_context("job-1", 1):
            log.info("breadcrumb %s", WORDS)
            try:
                explode(WORDS)
            except ValueError:
                log.exception("could not answer %s", WORDS)
        event = self.only_event()
        self.assertNotIn(WORDS, json.dumps(event))
        cause, raised = event["exception"]["values"]
        self.assertEqual((cause["type"], raised["type"]), ("KeyError", "ValueError"))
        self.assertEqual(raised["stacktrace"]["frames"][-1]["function"], "explode")
        self.assertEqual(event["logentry"], {"message": "could not answer %s"})
        self.assertEqual(event["tags"], {"request_id": "req-1", "job_id": "job-1"})
        self.assertEqual(event["server_name"], "api")

    def test_a_route_that_fails_is_reported_once_with_its_request_and_no_request_data(self):
        app = FastAPI()

        @app.post("/things/{thing_id}")
        def thing(thing_id: str, body: dict) -> None:
            explode(body["message"])

        app.add_middleware(logs.RequestLog)
        TestClient(app, raise_server_exceptions=False).post(
            f"/things/{WORDS}?q={WORDS}", json={"message": WORDS},
            headers={"Authorization": f"Bearer {WORDS}", "Referer": WORDS},
        )
        event = self.only_event()
        self.assertNotIn(WORDS, json.dumps(event))
        self.assertNotIn("request", event)
        self.assertIn("request_id", event["tags"])

    def test_a_warning_is_not_an_error(self):
        log.warning("something odd about %s", WORDS)
        sentry_sdk.flush()
        self.assertEqual(self.sent.events, [])


class ScrubTest(unittest.TestCase):
    """The allowlist by itself, given more than the SDK is set to collect."""

    def test_only_what_is_listed_comes_through(self):
        frame = {"function": "answer", "lineno": 3, "vars": {"body": WORDS}}
        event = reporting.scrub(
            {
                "level": "error", "message": WORDS, "extra": {"a": WORDS},
                "user": {"email": WORDS}, "request": {"url": WORDS}, "transaction": WORDS,
                "breadcrumbs": {"values": [{"message": WORDS}]}, "contexts": {"a": {"b": WORDS}},
                "modules": {"a": WORDS}, "tags": {"a": WORDS},
                "logentry": {"message": "%s", "params": [WORDS], "formatted": WORDS},
                "exception": {"values": [{
                    "type": "ValueError", "value": WORDS, "stacktrace": {"frames": [frame]},
                    "mechanism": {"type": "logging", "data": {"a": WORDS}},
                }]},
            },
            {},
        )
        self.assertNotIn(WORDS, json.dumps(event))
        [value] = event["exception"]["values"]
        self.assertEqual(value["stacktrace"]["frames"], [{"function": "answer", "lineno": 3}])


class OffTest(unittest.TestCase):
    def test_nothing_starts_without_a_dsn(self):
        with patch.object(settings, "sentry_dsn", None), \
                patch.object(sentry_sdk, "init") as init:
            reporting.setup("api")
        init.assert_not_called()


if __name__ == "__main__":
    unittest.main()
