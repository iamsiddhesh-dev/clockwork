"""EXPLAIN ANALYZE of the read queries, without and with a migration's indexes.

    DATABASE_URL=postgresql://postgres:postgres@localhost:54322/postgres \\
        PYTHONPATH=src python scripts/explain_reads.py db/013_read_indexes.sql

The queries are the ones repo/ really sends: each function is called, and what
it executed is explained. They run in a database made for the purpose and
dropped afterwards, holding the migrations before the named one, then with it
applied. Rows are committed and vacuumed, so plans are what a settled table
would get. Local servers only.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
from psycopg.rows import dict_row

from clockwork.repo import (
    accounts,
    approvals,
    dashboard,
    deals,
    invoices,
    opportunities,
    profiles,
    quotes,
    runs,
    search,
    tasks,
    threads,
)

#: One busy workspace among many quieter ones.
BUSY = {
    "agent_run": 3000, "agent_event": 30000, "token_ledger": 8000, "thread": 1000,
    "opportunity": 4000, "approval": 1500, "task": 1000,
}
QUIET_WORKSPACES = 200
QUIET_SHARE = 0.01
REPEATS = 7
SCRATCH_DATABASE = "clockwork_explain"
ROOT = Path(__file__).resolve().parents[1]
ROLES_SQL = ROOT.parents[1] / "infra" / "init-roles.sql"


class Recorder:
    """Stands in for a connection, noting what a repo function sends."""

    def __init__(self, conn):
        self.conn, self.sent = conn, []

    def execute(self, query, params=None):
        self.sent.append((query, params))
        return self.conn.execute(query, params)


def seed(conn, user: str, share: float) -> None:
    n = {table: max(1, int(count * share)) for table, count in BUSY.items()}
    p = {"u": user, **n}
    for statement in (
        """insert into profile (user_id, name) values (%(u)s, 'x')""",
        """insert into thread (user_id, contact_name, contact_email, last_message_at, created_at)
           select %(u)s, 'contact ' || g, g || '@example.com', now() - g * interval '1 hour',
                  now() - g * interval '1 hour'
           from generate_series(1, %(thread)s) g""",
        """insert into message (thread_id, user_id, direction, body, sent_at)
           select t.id, t.user_id, 'inbound', repeat('words ', 40),
                  t.created_at + g * interval '1 minute'
           from thread t, generate_series(1, 4) g where t.user_id = %(u)s""",
        """insert into deal (user_id, thread_id, intent, stage, updated_at)
           select user_id, id, 'work ' || id,
                  (array['new','qualified','quoted','won','lost'])[1 + floor(random() * 5)],
                  created_at
           from thread where user_id = %(u)s""",
        """insert into quote (user_id, deal_id, total, status, created_at)
           select user_id, id, 500, (array['sent','accepted','declined'])[1 + floor(random() * 3)],
                  updated_at
           from deal where user_id = %(u)s and stage in ('quoted', 'won', 'lost')""",
        """insert into invoice
               (user_id, deal_id, quote_id, number, amount, status, issued_at, due_at, created_at)
           select user_id, deal_id, id, 'INV-' || row_number() over (), total,
                  (array['sent','paid'])[1 + floor(random() * 2)], created_at,
                  created_at + interval '14 days', created_at
           from quote where user_id = %(u)s and status = 'accepted'""",
        """insert into source (user_id, kind, name) values (%(u)s, 'hacker_news', 'HN')""",
        """insert into opportunity
               (user_id, source_id, external_id, title, body, fit_score, status, posted_at,
                link_checked_at)
           select %(u)s, s.id, g::text, 'posting ' || g, repeat('text ', 200),
                  case when g %% 3 = 0 then null else g %% 100 end,
                  case when g %% 9 = 0 then 'dismissed' when g %% 3 = 0 then 'new' else 'scored' end,
                  now() - g * interval '1 hour', now() - (g %% 500) * interval '1 hour'
           from generate_series(1, %(opportunity)s) g, source s where s.user_id = %(u)s""",
        """insert into agent_run (user_id, trigger_type, status, outcome, started_at)
           select %(u)s, 'manual', 'completed', 'did work ' || g, now() - g * interval '1 hour'
           from generate_series(1, %(agent_run)s) g""",
        """insert into agent_event (run_id, user_id, seq, kind, tool_name, cost_usd, created_at)
           select r.id, r.user_id, g, 'tool_call', 'score_fit', 0.001,
                  r.started_at + g * interval '1 second'
           from agent_run r, generate_series(1, 10) g
           where r.user_id = %(u)s limit %(agent_event)s""",
        """insert into token_ledger (user_id, role, model_id, cost_usd, created_at)
           select %(u)s, 'writer', 'm', 0.001, now() - g * interval '20 minutes'
           from generate_series(1, %(token_ledger)s) g""",
        """insert into approval (user_id, action_type, risk, status, payload, decided_at,
                                 created_at)
           select %(u)s, 'send_email', 'medium',
                  case when g %% 50 = 0 then 'pending' else 'executed' end,
                  jsonb_build_object('thread_id', gen_random_uuid(), 'body', repeat('x', 500)),
                  now() - g * interval '1 hour', now() - g * interval '1 hour'
           from generate_series(1, %(approval)s) g""",
        """insert into task (user_id, kind, subject_type, subject_id, due_at, status)
           select %(u)s, 'follow_up', 'thread', gen_random_uuid(),
                  now() + (g - 5) * interval '1 hour',
                  case when g %% 20 = 0 then 'pending' else 'done' end
           from generate_series(1, %(task)s) g""",
    ):
        conn.execute(statement, p)


def calls(user: str, thread: str, run: str):
    """(name, function, arguments) for every read worth timing."""
    now = datetime.now(timezone.utc)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    me = {"user_id": user}
    page = {**me, "limit": 25, "offset": 0}
    find = {**me, "pattern": "%work 12%", "limit": 8}
    yield "account by email", lambda c: accounts.find_by_email(c, "nobody@example.com")
    for name, fn, kw in (
        ("summary counts", dashboard.status, {**me, "day_start": day}),
        ("pipeline figures", dashboard.figures, {**me, "now": now}),
        ("recent runs", dashboard.recent_runs, {**me, "window": 40, "show": 5}),
        ("tool usage", dashboard.tool_usage, {**me, "window": 120}),
        ("activity", dashboard.activity, {**me, "limit": 8}),
        ("daily costs", dashboard.daily_costs, {**me, "since": day - timedelta(days=13)}),
        ("runs page", runs.newest_first, {**me, "limit": 30, "offset": 0}),
        ("threads page", threads.latest_first, page),
        ("deals page", deals.recently_updated, page),
        ("closed deals", deals.closed, me),
        ("opportunities page", opportunities.best_first,
         {**page, "status": None, "include_dismissed": False}),
        ("source counts", opportunities.counts_by_source, me),
        ("unscored postings", opportunities.unscored, {**me, "limit": 200}),
        ("links to check", opportunities.links_to_check, {**me, "limit": 120}),
        ("quotes", quotes.newest_first, me),
        ("invoices", invoices.newest_first, me),
        ("pending approvals", approvals.waiting, {**me, "status": "pending"}),
        ("decided approvals", approvals.decided,
         {**me, "statuses": ["approved", "executed", "rejected", "failed"], "limit": 30}),
        ("upcoming tasks", tasks.upcoming, {**me, "limit": 4}),
        ("profile", profiles.get, me),
        ("search opportunities", search.opportunities, find),
        ("search messages", search.messages, find),
        ("search runs", search.runs, find),
    ):
        yield name, lambda c, fn=fn, kw=kw: fn(c, **kw)
    yield "due tasks, all workspaces", tasks.due_across_workspaces
    yield "run events", lambda c: runs.events(c, run, user_id=user)
    yield "thread messages", lambda c: threads.messages(c, thread, user_id=user)
    yield "deal on thread", lambda c: deals.on_thread(c, thread, user_id=user)


def scans(plan: dict) -> list[str]:
    """How each table is reached."""
    found = []
    node = plan["Node Type"]
    if "Index Name" in plan:
        found.append(f"{plan['Index Name']}")
    elif node == "Seq Scan":
        found.append(f"seq {plan['Relation Name']}")
    for child in plan.get("Plans", []):
        found += scans(child)
    return found


def explain(conn, query, params) -> tuple[float, str]:
    times, how = [], ""
    for _ in range(REPEATS):
        report = conn.execute(f"explain (analyze, format json) {query}", params).fetchone()
        top = report["QUERY PLAN"][0]
        times.append(top["Execution Time"])
        how = ", ".join(dict.fromkeys(scans(top["Plan"]))) or "-"
    return statistics.median(times), how


def delete_cost(conn, user: str) -> tuple[float, str]:
    """Deleting a workspace, where time goes into the foreign key checks."""
    with conn.transaction(force_rollback=True):
        report = conn.execute(
            "explain (analyze, format json) delete from account where id = %s", [user]
        ).fetchone()["QUERY PLAN"][0]
    slow = sorted(report.get("Triggers", []), key=lambda t: -t["Time"])[:6]
    how = ", ".join(f"{t.get('Constraint Name', t['Trigger Name'])} {t['Time']:.0f}ms" for t in slow)
    return report["Execution Time"], how


def build(conn, migration: Path) -> tuple[str, str, str]:
    """Schema up to the migration, then rows. Returns ids to query by."""
    conn.execute(ROLES_SQL.read_text(encoding="utf-8"))
    for path in sorted(migration.parent.glob("*.sql")):
        if path.name < migration.name:
            conn.execute(path.read_text(encoding="utf-8"))
    with conn.transaction():
        conn.execute("select setseed(0.5)")
        users = [
            str(conn.execute("insert into account default values returning id").fetchone()["id"])
            for _ in range(QUIET_WORKSPACES + 1)
        ]
        seed(conn, users[0], 1)
        for user in users[1:]:
            seed(conn, user, QUIET_SHARE)
    busy = users[0]
    found = [
        str(conn.execute(f"select id from {table} where user_id = %s limit 1", [busy])
            .fetchone()["id"])
        for table in ("thread", "agent_run")
    ]
    return busy, found[0], found[1]


def measure(conn, user: str, recorded: list) -> list[tuple[float, str]]:
    conn.execute("vacuum analyze")
    results = [explain(conn, query, params) for _, query, params in recorded]
    return results + [delete_cost(conn, user)]


def compare(url: str, migration: Path) -> None:
    with psycopg.connect(url, autocommit=True, row_factory=dict_row) as conn:
        busy, thread, run = build(conn, migration)
        recorded = []
        for name, call in calls(busy, thread, run):
            recorder = Recorder(conn)
            call(recorder)
            recorded.append((name, *recorder.sent[0]))

        before = measure(conn, busy, recorded)
        conn.execute(migration.read_text(encoding="utf-8"))
        after = measure(conn, busy, recorded)

    print("| query | before ms | after ms | reached by, after |")
    print("|---|---|---|---|")
    names = [name for name, _, _ in recorded] + ["delete the workspace"]
    for name, (was, _), (now, how) in zip(names, before, after, strict=True):
        print(f"| {name} | {was:.2f} | {now:.2f} | {how} |")
    print("\nbefore, reached by:")
    for name, (_, how) in zip(names, before, strict=True):
        print(f"  {name}: {how}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("migration", type=Path)
    args = parser.parse_args()
    url = urlparse(os.environ.get("DATABASE_URL", ""))
    if url.hostname not in ("localhost", "127.0.0.1"):
        print("DATABASE_URL must point at a local server", file=sys.stderr)
        return 1

    with psycopg.connect(urlunparse(url), autocommit=True) as server:
        server.execute(f"drop database if exists {SCRATCH_DATABASE}")
        server.execute(f"create database {SCRATCH_DATABASE}")
        try:
            compare(urlunparse(url._replace(path=f"/{SCRATCH_DATABASE}")), args.migration.resolve())
        finally:
            server.execute(f"drop database {SCRATCH_DATABASE} with (force)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
