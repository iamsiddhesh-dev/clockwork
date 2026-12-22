"""What happens to queued work when the free model allowance runs out.

    PYTHONPATH=src DATABASE_URL=postgresql://postgres:postgres@localhost:54322/postgres \
        python scripts/measure_degradation.py

Real jobs, the real router and the real allowance counts in postgres, against a
provider faked in this process. Three cases:

- every provider refuses for an hour: a payment reminder, a scoring run, a
  client message and a pitch are queued, picked up six times while the
  allowance is out, and then it comes back;
- six requests are left of the day, and a scoring run is queued ahead of a
  payment reminder and a pitch that someone is waiting for;
- the same requirements are extracted from the same conversation twice.

Stop compose's `worker` first. Refuses any database that is not on this machine.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path

LOCAL = "postgresql://postgres:postgres@localhost:54322/postgres"
os.environ.setdefault("DATABASE_URL", LOCAL)
os.environ.update({"GROQ_API_KEY": "fake", "GEMINI_API_KEY": "", "OPENROUTER_API_KEY": ""})

import httpx  # noqa: E402
import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from rows import insert  # noqa: E402

from clockwork import models, worker  # noqa: E402
from clockwork.config import settings  # noqa: E402
from clockwork.context import run_context  # noqa: E402
from clockwork.db import as_user, transaction  # noqa: E402
from clockwork.llm import client  # noqa: E402
from clockwork.llm.providers import Budget, Candidate  # noqa: E402
from clockwork.runs import queue_run  # noqa: E402
from clockwork.tools.batch_a import extract_requirements  # noqa: E402

#: Times each job is picked up again while the allowance is out.
PICKUPS = 6


class Provider:
    def __init__(self):
        self.out = False
        self.asked = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.out:
            return httpx.Response(
                429, headers={"retry-after": "3600"},
                json={"error": {"message": "the day is spent", "code": "rate_limit_exceeded"}},
            )
        self.asked += 1
        asked = json.loads(request.content)
        offered = [t["function"]["name"] for t in asked.get("tools") or []]
        calls, text = [], None
        if "get_thread" in offered:
            thread = re.search(r"thread ([0-9a-f-]{36})", asked["messages"][1]["content"]).group(1)
            done = sum(m["role"] == "tool" for m in asked["messages"])
            plan = [("get_thread", {"thread_id": thread}), ("draft_reply", {"thread_id": thread})]
            if done < len(plan):
                calls = [plan[done]]
            else:
                text = "I drafted a reply."
        elif offered == ["BatchFitScores"]:
            numbers = re.findall(r"^POSTING (\d+)$", asked["messages"][-1]["content"], re.M)
            calls = [("BatchFitScores", {"scores": [
                {"posting": int(n), "score": 55, "rationale": "A fair fit.",
                 "evidence": ["[S1] React work"], "concerns": []}
                for n in numbers
            ]})]
        elif offered == ["ExtractedRequirements"]:
            calls = [("ExtractedRequirements", {"intent": "a web app"})]
        else:
            text = "Hi Dana, yes, I can start on Monday."
        message = {"role": "assistant", "content": text}
        if calls:
            message["tool_calls"] = [
                {"id": f"call_{self.asked}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(arguments)}}
                for name, arguments in calls
            ]
        return httpx.Response(200, json={
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": len(request.content) // 4, "completion_tokens": 40},
        })


class Workspace:
    """One throwaway workspace with its own allowance."""

    def __init__(self, db: psycopg.Connection):
        self.db = db
        self.id = str(db.execute("insert into account default values returning id").fetchone()["id"])
        self.budget = f"measure/{self.id}"
        self.runs: dict[str, str] = {}
        db.execute(
            "insert into profile (user_id, name, skills) values (%s, 'Sam', array['React', 'Stripe'])",
            [self.id],
        )
        budget = Budget(self.budget, requests_day=100)
        for role in models.CHAINS:
            models.CHAINS[role] = (Candidate("groq", "groq/fake", (0.15, 0.60), budget),)

    def thread(self) -> str:
        thread = insert(
            self.db, "thread", user_id=self.id, contact_name="Dana", channel="intake_form"
        )
        insert(
            self.db, "message", user_id=self.id, thread_id=thread, direction="inbound",
            body="Can you build us a web app?",
        )
        return thread

    def invoice(self) -> str:
        deal = insert(self.db, "deal", user_id=self.id, thread_id=self.thread())
        return insert(
            self.db, "invoice", user_id=self.id, deal_id=deal, number="INV-0001", amount=1200,
            status="sent", due_at="2026-01-10T00:00:00Z",
        )

    def postings(self, count: int) -> list[str]:
        source = insert(self.db, "source", user_id=self.id, kind="remotive", name="Remotive")
        return [
            insert(
                self.db, "opportunity", user_id=self.id, source_id=source, external_id=str(n),
                title=f"React and Stripe build {n}", body="We need React and Stripe work.",
            )
            for n in range(count)
        ]

    def queue(self, name: str, kind: str, **payload) -> None:
        with as_user(self.id), transaction() as conn:
            self.runs[name] = queue_run(
                conn, user_id=self.id, kind=kind, label=name,
                trigger_ref=payload.get("trigger_ref"), payload=payload,
            )

    def pick_up(self) -> None:
        """Whatever the wait was, it is over."""
        self.db.execute(
            "update job set run_after = now() where user_id = %s and status = 'queued'", [self.id]
        )
        worker.drain(600, user_id=self.id)

    def one(self, sql: str) -> int:
        return self.db.execute(sql, {"user": self.id}).fetchone()["n"]

    def state(self, asked: int) -> str:
        jobs = {
            status: self.one(
                f"select count(*) as n from job where user_id = %(user)s and status = '{status}'"
            )
            for status in ("succeeded", "queued", "dead")
        }
        drafts = self.one("select count(*) as n from approval where user_id = %(user)s")
        by_keyword = self.one(
            "select count(*) as n from opportunity where user_id = %(user)s "
            "and fit_evidence->>'method' = 'keywords'"
        )
        by_model = self.one(
            "select count(fit_score) as n from opportunity where user_id = %(user)s"
        ) - by_keyword
        return (
            f"jobs {jobs['succeeded']} done, {jobs['queued']} waiting, {jobs['dead']} dead · "
            f"{drafts} drafts · scored {by_model} by a model, {by_keyword} by keyword · "
            f"{asked} requests"
        )

    def lines(self) -> None:
        for name, run in self.runs.items():
            row = self.db.execute(
                "select status, outcome from agent_run where id = %s", [run]
            ).fetchone()
            print(f"    {name:<16} {row['status']:<10} {row['outcome']}")


@contextmanager
def workspace(db: psycopg.Connection):
    space = Workspace(db)
    try:
        yield space
    finally:
        db.execute("delete from llm_budget where budget = %s", [space.budget])
        db.execute("delete from account where id = %s", [space.id])


def out_for_an_hour(db: psycopg.Connection, provider: Provider) -> None:
    print("every provider refuses for an hour")
    with workspace(db) as space:
        invoice, thread, postings = space.invoice(), space.thread(), space.postings(10)
        provider.out, provider.asked = True, 0
        space.queue("reminder", "chase_invoice", invoice_id=invoice)
        space.queue("scoring", "score_opportunities", limit=10)
        space.queue(
            "client message", "run_agent", trigger_type="message", trigger_ref=thread,
            prompt=f"A client wrote on thread {thread}.",
        )
        space.queue("pitch", "draft_pitch", opportunity_id=postings[0])
        for _ in range(PICKUPS):
            space.pick_up()
        print(f"  after {PICKUPS} pick-ups: {space.state(provider.asked)}")
        space.lines()
        provider.out = False
        db.execute("delete from llm_budget where budget = %s", [space.budget])
        for _ in range(PICKUPS):
            space.pick_up()
        print(f"  once it is back:  {space.state(provider.asked)}")
        space.lines()


def six_left(db: psycopg.Connection, provider: Provider) -> None:
    print("six requests left of the day's hundred")
    with workspace(db) as space:
        invoice, postings = space.invoice(), space.postings(30)
        db.execute("insert into llm_budget (budget) values (%s)", [space.budget])
        db.execute(
            "insert into llm_bucket (budget, metric, capacity, remaining, refilled_at) "
            "values (%s, 'requests_day', 100, 6, now())", [space.budget],
        )
        provider.out, provider.asked = False, 0
        space.queue("scoring", "score_opportunities", limit=30)
        worker.drain(600, user_id=space.id)
        space.queue("reminder", "chase_invoice", invoice_id=invoice)
        space.queue("pitch", "draft_pitch", opportunity_id=postings[0])
        worker.drain(600, user_id=space.id)
        print(f"  {space.state(provider.asked)}")
        space.lines()


def twice(db: psycopg.Connection, provider: Provider) -> None:
    print("the same conversation read twice")
    with workspace(db) as space:
        thread = space.thread()
        provider.out, provider.asked = False, 0
        with run_context(user_id=space.id, run_id=None):
            extract_requirements(thread)
            extract_requirements(thread)
        print(f"  {provider.asked} requests")


def main() -> None:
    logging.disable(logging.CRITICAL)
    if not any(host in settings.database_url for host in ("@localhost", "@127.0.0.1")):
        raise SystemExit("point DATABASE_URL at the local stack")
    provider = Provider()
    http = httpx.Client(transport=httpx.MockTransport(provider))
    client._http = lambda: http
    with psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row) as db:
        out_for_an_hour(db, provider)
        six_left(db, provider)
        twice(db, provider)


if __name__ == "__main__":
    main()
