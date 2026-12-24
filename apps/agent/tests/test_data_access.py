"""Table access stays in repo/, every query there names a workspace, and only
the job queue's upkeep and workspace deletion bypass row level security.

Read from the source, so it needs no database and cannot be skipped.
"""

import ast
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "clockwork"
REPO = SRC / "repo"

#: Methods that send SQL (or, `table`/`rpc`, a query through a REST client).
SENDS_A_QUERY = {"execute", "executemany", "cursor", "copy", "table", "rpc"}
#: Libraries that reach the database some other way than db.py.
OTHER_CLIENTS = {"supabase", "postgrest", "sqlalchemy", "asyncpg", "psycopg2"}

#: repo functions that have no workspace to name.
WITHOUT_USER_ID = {
    "page",  # helpers, given a whole statement and its params
    "one",
    # The worker serves every workspace (worker.py). As a workspace, row
    # level security still limits each of these to its own rows.
    "jobs.lease",  # takes the next job of any workspace; one with user_id
    "jobs.promote_due_tasks",  # likewise
    "jobs.promote_mail_checks",  # every mailbox due one; only upkeep calls it
    "jobs.reap",
    "jobs.durations",
    "jobs.forget_finished",
    "accounts.forget_idle_demos",  # idle demos of every visitor; only upkeep calls it
    "jobs.seconds_to_next",
    "idempotency.forget_expired",
    "llm_cache.forget_expired",
    # The free model allowance, which every workspace spends.
    "llm.reserve",
    "llm.settle",
    "llm.give_back",  # the demo's limits are named by workspace, in the budget
    "llm.day_spent",
    "llm.forget_idle",  # the intake form's limits, which are nobody's rows either
    # The ops page and the counts behind it, which are about every workspace.
    "ops.tally",
    "ops.forget_old",
    "ops.tallies",
    "ops.queue",
    "ops.lag",
    "ops.dead_jobs",
    "ops.allowances",
    "ops.spent_since",
    "ops.approval_latency",
}

#: The only functions that may run as the table owner, past row level
#: security (docs/adr/0007-row-level-security.md).
AS_SERVICE = {
    # the demo's limits are kept with the model allowances, which are nobody's rows
    "demo_limit.py _take",
    "demo_limit.py _give_back",
    "demo_limit.py room_for_demo",
    "worker.py _upkeep",  # reaps leases and promotes due tasks in every workspace
    "worker.py _lease_next",  # takes the next job, whoever it belongs to
    "worker.py _seconds_to_next_job",  # when the soonest queued job may run
    "llm/capacity.py reserve",  # the free model allowance, which is nobody's row
    "llm/capacity.py _settle",  # likewise
    "intake.py _take",  # the intake form's limits, kept in the same rows
    "auth.py delete_account",  # removes the sign-in from auth.users too
    "ops.py report",  # the ops page, which only the owner's route calls
    "worker.py _count_expired",  # counts in ops_tally, which is nobody's row
}


def parsed(paths):
    for path in sorted(paths):
        yield path, ast.parse(path.read_text(encoding="utf-8"))


def imported(node):
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom) and not node.level:
        return [node.module or ""]
    return []


class TestDataAccess(unittest.TestCase):
    def test_only_the_repo_sends_queries(self):
        found = [
            f"{path.relative_to(SRC)}:{node.lineno} .{node.func.attr}()"
            for path, tree in parsed(SRC.rglob("*.py"))
            if REPO not in path.parents and path != SRC / "db.py"
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in SENDS_A_QUERY
        ]
        self.assertEqual(found, [], "move these into clockwork/repo/")

    def test_no_other_database_client_is_imported(self):
        found = [
            f"{path.relative_to(SRC)}:{node.lineno} {name}"
            for path, tree in parsed(SRC.rglob("*.py"))
            for node in ast.walk(tree)
            for name in imported(node)
            if name.split(".")[0] in OTHER_CLIENTS
        ]
        self.assertEqual(found, [])

    def test_every_repo_function_requires_a_workspace(self):
        missing = []
        for path, tree in parsed(REPO.glob("*.py")):
            for node in tree.body:
                if not isinstance(node, ast.FunctionDef) or node.name.startswith("_"):
                    continue
                name = node.name if path.stem == "__init__" else f"{path.stem}.{node.name}"
                required = {
                    arg.arg
                    for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults)
                    if default is None
                }
                if "user_id" not in required and name not in WITHOUT_USER_ID:
                    missing.append(name)
        self.assertEqual(missing, [], "add a required keyword-only user_id")

    def test_only_the_allowed_functions_bypass_row_level_security(self):
        found = set()
        for path, tree in parsed(SRC.rglob("*.py")):
            if path == SRC / "db.py":
                continue
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for node in ast.walk(fn):
                    called = node.func if isinstance(node, ast.Call) else None
                    name = getattr(called, "id", None) or getattr(called, "attr", None)
                    if name == "as_service":
                        found.add(f"{path.relative_to(SRC).as_posix()} {fn.name}")
        self.assertEqual(found, AS_SERVICE)


if __name__ == "__main__":
    unittest.main()
