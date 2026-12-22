"""What several instances sharing one free allowance cost each other.

    PYTHONPATH=src DATABASE_URL=postgresql://postgres:postgres@localhost:54322/postgres \
        python scripts/measure_gateway.py

Two fake providers on this machine. The first either enforces a limit the way
groq does (10 requests a minute, refilling continuously) or is down and takes
a second to say so. The second always answers. Six processes, each standing
for a serverless instance, make five calls each. No real provider is called.

Prints what the first provider was asked and refused, and how long the calls
took. Refuses any database that is not on this machine.
"""

from __future__ import annotations

import json
import statistics
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from multiprocessing import get_context
from typing import Any

INSTANCES = 6
CALLS = 5
PER_MINUTE = 10
SECONDS_TO_ANSWER = 0.2
SECONDS_TO_FAIL = 1.0


class FakeProviders(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, scenario: str):
        super().__init__(("127.0.0.1", 0), Handler)
        self.scenario = scenario
        self.lock = threading.Lock()
        self.left, self.at = float(PER_MINUTE), time.monotonic()
        self.answered = self.refused = 0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def take(self) -> float:
        """0 if there is room, else seconds until there is."""
        with self.lock:
            now = time.monotonic()
            self.left = min(PER_MINUTE, self.left + (now - self.at) * PER_MINUTE / 60)
            self.at = now
            if self.left >= 1:
                self.left -= 1
                self.answered += 1
                return 0.0
            self.refused += 1
            return (1 - self.left) * 60 / PER_MINUTE


class Handler(BaseHTTPRequestHandler):
    server: FakeProviders

    def log_message(self, *_: Any) -> None:
        pass

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path.startswith("/first"):
            if self.server.scenario == "down":
                with self.server.lock:
                    self.server.refused += 1
                time.sleep(SECONDS_TO_FAIL)
                return self.answer(503, {"error": {"message": "overloaded", "code": 503}})
            if wait := self.server.take():
                return self.answer(
                    429, {"error": {"message": "slow down", "code": "rate_limit_exceeded"}},
                    {"retry-after": str(round(wait, 2))},
                )
        time.sleep(SECONDS_TO_ANSWER)
        usage = {"prompt_tokens": 50, "completion_tokens": 5, "total_tokens": 55}
        base = {"id": "x", "created": 1, "model": "fake", "usage": usage}
        message = {"role": "assistant", "content": "ok"}
        if not asked.get("stream"):
            choice = {"index": 0, "message": message, "finish_reason": "stop"}
            return self.answer(200, {**base, "object": "chat.completion", "choices": [choice]})
        choice = {"index": 0, "delta": message, "finish_reason": "stop"}
        chunk = {**base, "object": "chat.completion.chunk", "choices": [choice]}
        self.send_bytes(
            200, f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode(), "text/event-stream", {}
        )

    def answer(self, status: int, body: dict, headers: dict | None = None) -> None:
        self.send_bytes(status, json.dumps(body).encode(), "application/json", headers or {})

    def send_bytes(self, status: int, body: bytes, kind: str, headers: dict) -> None:
        self.send_response(status)
        for name, value in {"content-type": kind, "content-length": len(body), **headers}.items():
            self.send_header(name, str(value))
        self.end_headers()
        self.wfile.write(body)


def instance(prepare: Callable, url: str, ready: Any, results: Any) -> None:
    """One process: `prepare(url)` returns the function that makes a call."""
    call = prepare(url)
    ready.wait()
    for _ in range(CALLS):
        started = time.perf_counter()
        call()
        results.put(time.perf_counter() - started)


def gateway(url: str) -> Callable[[], Any]:
    from clockwork.llm import providers
    from clockwork.llm.providers import Budget, Candidate
    from clockwork.llm.router import Router

    providers.BASE_URLS.update(groq=f"{url}/first", gemini=f"{url}/second")
    first = Candidate("groq", "groq/fake", (0, 0), Budget("measure/first", requests_minute=PER_MINUTE))
    second = Candidate("gemini", "gemini/fake", (0, 0), Budget("measure/second"))
    hello = [{"role": "user", "content": "hello"}]
    # The first call of a process connects to postgres and loads certificates.
    Router([second], expected_output=10).complete(hello)
    router = Router([first, second], expected_output=10)
    return lambda: router.complete(hello)


def run(scenario: str, prepare: Callable) -> None:
    server = FakeProviders(scenario)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ctx = get_context("spawn")
    ready, results = ctx.Barrier(INSTANCES), ctx.Queue()
    processes = [
        ctx.Process(target=instance, args=(prepare, server.url, ready, results))
        for _ in range(INSTANCES)
    ]
    for process in processes:
        process.start()
    took = sorted(results.get(timeout=120) for _ in range(INSTANCES * CALLS))
    for process in processes:
        process.join()
    server.shutdown()
    print(
        f"{scenario}: {len(took)} calls | first provider answered {server.answered}, "
        f"refused {server.refused} | median {statistics.median(took):.2f}s, "
        f"slowest {took[-1]:.2f}s, total {sum(took):.1f}s",
        flush=True,
    )


def main() -> None:
    import psycopg

    from clockwork.config import settings

    if not any(host in settings.database_url for host in ("@localhost", "@127.0.0.1")):
        raise SystemExit("point DATABASE_URL at the local stack")
    with psycopg.connect(settings.database_url, autocommit=True) as db:
        for scenario in ("limited", "down"):
            db.execute("delete from llm_budget where budget like 'measure/%'")
            run(scenario, gateway)
        db.execute("delete from llm_budget where budget like 'measure/%'")


if __name__ == "__main__":
    main()
