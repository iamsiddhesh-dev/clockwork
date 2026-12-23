"""The ops page: how the deployment is doing, for whoever runs it.

It reads past row level security, so only the owner's route may call it
(api.py, `owner_only`).
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .db import as_service, connection
from .demo_limit import PREFIX as DEMO_BUDGETS
from .intake import PREFIX as INTAKE_BUDGETS
from .ledger import start_of_day
from .llm.providers import Budget
from .models import CHAINS
from .repo import jobs, ops

#: How far back the counts, the job lag and the approval times look.
CALL_HOURS = 24
LAG_DAYS = 7
APPROVAL_DAYS = 30
DEAD_SHOWN = 10


def _budgets() -> dict[str, Budget]:
    return {c.budget.name: c.budget for chain in CHAINS.values() for c in chain}


def left_now(row: dict, budget: Budget | None, now: datetime) -> float:
    """What a bucket holds by now. It is refilled only when someone asks of it
    (db/019, `llm_refill`), so what is stored may be hours old."""
    capacity, remaining = row["capacity"], row["remaining"]
    then = datetime.fromisoformat(row["refilled_at"])
    daily = row["metric"].endswith("_day")
    if daily and budget is not None and budget.day_zone is not None:
        zone = ZoneInfo(budget.day_zone)
        return capacity if then.astimezone(zone).date() < now.astimezone(zone).date() else remaining
    elapsed = max(0.0, (now - then).total_seconds())
    return min(capacity, remaining + capacity * elapsed / (86_400 if daily else 60))


def _allowances(rows: list[dict], now: datetime) -> list[dict]:
    """A line per allowance, with its two daily limits."""
    known = _budgets()
    out: dict[str, dict] = {}
    for row in rows:
        line = out.setdefault(row["budget"], {
            "budget": row["budget"], "requests_day": None, "tokens_day": None,
            "paused_until": None,
        })
        until = [t for t in (row["blocked_until"], row["open_until"])
                 if t and datetime.fromisoformat(t) > now]
        line["paused_until"] = max(until, default=None)
        if row["metric"].endswith("_day"):
            line[row["metric"]] = {
                "capacity": row["capacity"],
                "left": max(0, int(left_now(row, known.get(row["budget"]), now))),
            }
    return list(out.values())


def _calls(tallies: list[dict]) -> tuple[list[dict], int]:
    """A line per model: what came of what was asked of it, and its share of
    everything served. And the leases that ran out."""
    models: dict[str, dict] = {}
    expired = 0
    for row in tallies:
        if row["name"] == "job.lease_expired":
            expired += row["n"]
            continue
        line = models.setdefault(
            row["label"], {"budget": row["label"], "served": 0, "limited": 0,
                           "failed": 0, "skipped": 0}
        )
        outcome = row["name"].removeprefix("llm.")
        line[outcome if outcome in line else "failed"] += row["n"]
    everything = sum(line["served"] for line in models.values())
    for line in models.values():
        sent = line["served"] + line["limited"] + line["failed"]
        line["limited_rate"] = line["limited"] / sent if sent else None
        line["served_share"] = line["served"] / everything if everything else None
    return list(models.values()), expired


def report() -> dict:
    """Everything the page shows."""
    now = datetime.now(timezone.utc)
    with as_service(), connection() as conn:
        calls, expired = _calls(ops.tallies(conn, hours=CALL_HOURS))
        return {
            "queue": ops.queue(conn),
            "lag": ops.lag(conn, days=LAG_DAYS, waiting_priority=jobs.SOMEONE_IS_WAITING),
            "dead": ops.dead_jobs(conn, limit=DEAD_SHOWN),
            "leases_expired": expired,
            "calls": calls,
            "allowances": _allowances(ops.allowances(conn, excluding=[INTAKE_BUDGETS, DEMO_BUDGETS]), now),
            "spent_today": ops.spent_since(conn, since=start_of_day()),
            "approvals": ops.approval_latency(conn, days=APPROVAL_DAYS),
            "window": {
                "call_hours": CALL_HOURS, "lag_days": LAG_DAYS, "approval_days": APPROVAL_DAYS,
            },
        }
