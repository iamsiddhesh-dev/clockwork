"""A line of the log, and what names a request (logs.py)."""

import json
import logging
import sys
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from clockwork import logs
from clockwork.context import current_ids, job_context, request_context, run_context
from tests.logged import logged

log = logging.getLogger("clockwork.test")


def app() -> FastAPI:
    made = FastAPI()

    @made.get("/things/{thing_id}")
    def thing(thing_id: str) -> dict:
        log.info("looking")
        return {}

    @made.get("/broken")
    def broken() -> dict:
        raise ValueError("it broke")

    made.add_middleware(logs.RequestLog)
    return made


class TestLine(unittest.TestCase):
    def test_carries_the_ids_in_hand(self):
        with logged() as lines:
            with request_context("req-1"), job_context("job-1", 2):
                with run_context(user_id="00000000-0000-0000-0000-000000000001", run_id="run-1"):
                    log.info("ran %s", "it", extra={"seconds": 1.5})
            log.info("after")
        first, after = lines
        self.assertEqual(
            {k: first[k] for k in ("message", "level", "logger", "request_id", "run_id", "job_id")},
            {"message": "ran it", "level": "info", "logger": "clockwork.test",
             "request_id": "req-1", "run_id": "run-1", "job_id": "job-1"},
        )
        self.assertEqual(first["seconds"], 1.5)
        for name in ("request_id", "run_id", "job_id"):
            self.assertNotIn(name, after)

    def test_an_exception_stays_on_one_line(self):
        try:
            raise ValueError("first\nsecond")
        except ValueError:
            record = log.makeRecord(
                log.name, logging.ERROR, __file__, 1, "failed", (), sys.exc_info()
            )
        written = logs.JsonFormatter().format(record)
        self.assertNotIn("\n", written)
        self.assertIn("first\nsecond", json.loads(written)["exception"])


class TestRequestLog(unittest.TestCase):
    def setUp(self):
        self.http = TestClient(app(), raise_server_exceptions=False)

    def test_one_line_a_request_with_the_route_and_not_the_path(self):
        with logged() as lines:
            res = self.http.get("/things/a-secret-id?token=also-secret")
        named = res.headers["x-request-id"]
        looking, request = lines
        # The route runs on another thread, and the id follows it there.
        self.assertEqual(looking["request_id"], named)
        self.assertEqual(
            (request["method"], request["route"], request["status"], request["request_id"]),
            ("GET", "/things/{thing_id}", 200, named),
        )
        self.assertNotIn("secret", json.dumps(request))
        self.assertEqual(current_ids(), {})

    def test_each_request_is_named_anew(self):
        first, second = (self.http.get("/things/1").headers["x-request-id"] for _ in range(2))
        self.assertNotEqual(first, second)

    def test_a_failure_is_logged_with_its_request(self):
        with logged() as lines:
            res = self.http.get("/broken")
        self.assertEqual(res.status_code, 500)
        failed, request = lines
        self.assertIn("ValueError: it broke", failed["exception"])
        self.assertEqual(failed["request_id"], request["request_id"])
        self.assertEqual(request["status"], 500)

    def test_a_path_nothing_serves_is_not_written_down(self):
        with logged() as lines:
            self.http.get("/stop/whoever/their-secret")
        self.assertEqual(lines[-1]["route"], "unmatched")
        self.assertNotIn("their-secret", json.dumps(lines))


if __name__ == "__main__":
    unittest.main()
