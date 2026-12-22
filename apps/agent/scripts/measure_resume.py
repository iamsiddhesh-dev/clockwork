"""What a run costs when its worker is killed half way through.

    PYTHONPATH=src DATABASE_URL=postgresql://postgres:postgres@localhost:54322/postgres \
        python scripts/measure_resume.py

A client's reply, worked through as a real `run_agent` job against a fake
provider on this machine that always chooses the same tools: read the
conversation, score the lead, draft a reply, book a check-in, answer. A worker
process runs it and is killed while it waits for its first model reply; another
takes the job over. Then again, killed at the second reply, and so on. The last
case kills nobody: the model that writes the draft is out of allowance once.

Prints the model requests each case took, against a run nobody killed, and
what it left behind. Stop compose's `worker` first. Refuses any database that
is not on this machine.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from uuid import uuid4

AT_ONCE = 4
#: Longer than the api waits inside a job, so the job must come back later.
OUT_OF_ALLOWANCE_SECONDS = 45


class FakeProvider(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, thread: str, deal: str, *, die_at: int | None, limited: bool):
        super().__init__(("127.0.0.1", 0), Handler)
        self.plan = [
            ("get_thread", {"thread_id": thread}),
            ("qualify_lead", {"deal_id": deal}),
            ("draft_reply", {"thread_id": thread}),
            ("schedule_task", {
                "kind": "check_in", "subject_type": "deal", "subject_id": deal,
                "due_in_days": 5, "reason": "see how it went",
            }),
        ]
        self.die_at, self.limited = die_at, limited
        self.asked: list[tuple[str, int]] = []  # who asked, and roughly how many tokens
        self.lock = threading.Lock()
        self.reached = threading.Event()


class Handler(BaseHTTPRequestHandler):
    server: FakeProvider

    def log_message(self, *_: Any) -> None:
        pass

    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers["content-length"]))
        asked = json.loads(raw)
        offered = [t["function"]["name"] for t in asked.get("tools") or []]
        who = "agent" if "get_thread" in offered else "tool"
        with self.server.lock:
            if who == "tool" and not offered and self.server.limited:
                self.server.limited = False
                return self.answer(
                    429, {"error": {"message": "slow down", "code": "rate_limit_exceeded"}},
                    {"retry-after": str(OUT_OF_ALLOWANCE_SECONDS)},
                )
            self.server.asked.append((who, len(raw) // 4))
            if len(self.server.asked) == self.server.die_at:
                self.server.reached.set()
                return None  # the worker is dead before it could read a reply
        calls, text = [], None
        if who == "agent":
            done = [m for m in asked["messages"] if m["role"] == "tool"]
            if len(done) < len(self.server.plan):
                calls = [self.server.plan[len(done)]]
            else:
                drafted = any("approval_id" in str(m["content"]) for m in done)
                text = "I drafted a reply." if drafted else "I could not draft a reply."
        elif offered:
            calls = [(offered[0], {"intent": "an app", "score": "hot", "rationale": "clear ask"})]
        else:
            text = "Yes, I can start on Monday."
        message = {"role": "assistant", "content": text}
        if calls:
            message["tool_calls"] = [
                {"id": f"call_{uuid4().hex[:8]}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(arguments)}}
                for name, arguments in calls
            ]
        self.answer(200, {
            "id": "x", "object": "chat.completion", "created": 1, "model": "fake",
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": len(raw) // 4, "completion_tokens": 20},
        })

    def answer(self, status: int, body: dict, headers: dict | None = None) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        for name, value in {
            "content-type": "application/json", "content-length": str(len(data)), **(headers or {})
        }.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)


def work(url: str, user_id: str) -> None:
    """One worker process: drain one workspace against the fake provider."""
    from clockwork import models, worker
    from clockwork.llm import providers
    from clockwork.llm.providers import Budget, Candidate

    providers.BASE_URLS["groq"] = url
    for role in models.CHAINS:
        budget = Budget(f"measure/{user_id}/{role.value}")
        models.CHAINS[role] = (Candidate("groq", "groq/fake", (0.15, 0.60), budget),)
    print(json.dumps([
        {"status": r["status"], "outcome": r.get("outcome")}
        for r in worker.drain(600, user_id=user_id).ran
    ]))


def start_worker(url: str, user_id: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, __file__, "--work", url, user_id],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        env=os.environ | {"GROQ_API_KEY": "fake", "GEMINI_API_KEY": "", "OPENROUTER_API_KEY": ""},
    )


def finish(child: subprocess.Popen) -> list[dict]:
    out, err = child.communicate(timeout=120)
    if child.returncode:
        raise RuntimeError(err[-2000:])
    return json.loads(out.splitlines()[-1])


def measure(die_at: int | None = None, limited: bool = False) -> dict:
    import psycopg
    from psycopg.rows import dict_row
    from rows import insert

    from clockwork.config import settings
    from clockwork.db import as_user, transaction
    from clockwork.runs import queue_run

    with psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row) as db:
        user = str(db.execute("insert into account default values returning id").fetchone()["id"])
        try:
            insert(db, "profile", user_id=user, name="Sam")
            thread = insert(db, "thread", user_id=user, contact_name="Dana", channel="intake_form")
            deal = insert(db, "deal", user_id=user, thread_id=thread)
            insert(db, "message", user_id=user, thread_id=thread, direction="inbound", body="Free?")
            with as_user(user), transaction() as conn:
                run = queue_run(
                    conn, user_id=user, kind="run_agent", label="Reading a message",
                    trigger_type="message", trigger_ref=thread,
                    payload={"trigger_type": "message", "trigger_ref": thread, "prompt": "A reply."},
                )
            server = FakeProvider(thread, deal, die_at=die_at, limited=limited)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{server.server_address[1]}"

            worker = start_worker(url, user)
            first = None
            if die_at:
                if not server.reached.wait(60):
                    raise RuntimeError(f"never asked for reply {die_at}: {worker.poll()}")
                worker.kill()
                worker.communicate()
                db.execute(
                    "update job set lease_until = now() - interval '1 second' where user_id = %s",
                    [user],
                )
            else:
                [first] = finish(worker)
            if limited:
                db.execute("delete from llm_budget where budget like %s", [f"measure/{user}/%"])
                db.execute("update job set run_after = now() where user_id = %s", [user])
            if die_at or limited:
                finish(start_worker(url, user))
            server.shutdown()

            def count(table: str) -> int:
                return db.execute(
                    f"select count(*) as n from {table} where user_id = %s", [user]
                ).fetchone()["n"]

            ended = db.execute("select status, outcome from agent_run where id = %s", [run]).fetchone()
            in_ledger = db.execute(
                "select coalesce(sum(requests), 0) as n from token_ledger where user_id = %s", [user]
            ).fetchone()["n"]
            return {
                "requests": len(server.asked),
                "tokens": sum(tokens for _, tokens in server.asked),
                "in_ledger": in_ledger,
                "left": f"{count('approval')} draft, {count('task')} check-ins",
                "ended": f"{ended['status']}: {ended['outcome']}",
                "first": first,
            }
        finally:
            db.execute("delete from llm_budget where budget like %s", [f"measure/{user}/%"])
            db.execute("delete from account where id = %s", [user])


def line(name: str, r: dict) -> None:
    print(
        f"{name:<24} {r['requests']:>3} requests {r['tokens']:>6} tokens  "
        f"ledger {r['in_ledger']:>2}  {r['left']}  {r['ended']}", flush=True,
    )


def main() -> None:
    sys.path.insert(0, str(Path(__file__).parent))
    from clockwork.config import settings

    if not any(host in settings.database_url for host in ("@localhost", "@127.0.0.1")):
        raise SystemExit("point DATABASE_URL at the local stack")
    whole = measure()
    line("nobody killed", whole)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        killed = list(pool.map(measure, range(1, whole["requests"] + 1)))
        limited = pool.submit(measure, None, True).result()
    for at, r in enumerate(killed, start=1):
        line(f"killed at reply {at}", r)
    # The request the dead worker was waiting for is lost whatever we do.
    print(
        f"{len(killed)} killed runs: {sum(r['requests'] - whole['requests'] for r in killed)} "
        f"requests and {sum(r['tokens'] - whole['tokens'] for r in killed)} tokens over a whole run"
    )
    line("writer out of allowance", limited)
    print(f"{'':<24} first attempt: {limited['first']}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--work"]:
        work(*sys.argv[2:])
    else:
        main()
