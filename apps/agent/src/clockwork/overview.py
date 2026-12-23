"""What the dashboard shows, computed from real rows.

Every number on the Overview screen is derived here from the same tables
the agent writes to -- there is no separate analytics store and nothing
is estimated. Where a figure genuinely cannot be known yet (a success
rate with no completed runs), this returns None and the UI says so rather
than printing a confident zero.

Kept out of api.py because it is the only part of the HTTP surface doing
real aggregation, and because the Overview is the screen most likely to
grow another tile the week after a deadline.
"""

from datetime import datetime, timedelta

from .clock import now as clock_now
from .db import Conn, connection
from .ledger import DEFAULT_DAILY_CAP_USD, start_of_day
from .repo import dashboard, tasks, today

# How far back the cost sparkline looks. Two weeks is long enough to show
# a trend and short enough that every bar is a day the user remembers.
COST_WINDOW_DAYS = 14

# The clock across the top shows a week either side of now, and at most this
# many marks of each kind.
BAND_DAYS = 7
BAND_MARKS = 8

# The success rate and the lanes' timing look at recent history, not all of it.
RUN_WINDOW = 40
EVENT_WINDOW = 120
RECENT_RUNS = 5
ACTIVITY_ITEMS = 8
SCHEDULED_ITEMS = 4

# The four stages of the spine, in the order work moves through them.
# These are lanes of one agent's work, not separate agents -- the names
# describe which tools ran, and the UI labels them Workflows for exactly
# that reason.
WORKFLOWS = [
    {
        "key": "sourcing",
        "name": "Sourcing",
        "blurb": "Finds contract work and scores it against your profile.",
        "tools": ["score_fit"],
        "action_types": [],
    },
    {
        "key": "pitch",
        "name": "Pitching",
        "blurb": "Writes outreach citing your own past results.",
        "tools": ["draft_pitch"],
        "action_types": ["send_pitch"],
    },
    {
        "key": "quote",
        "name": "Quoting",
        "blurb": "Prices work off your rate. Totals computed in code.",
        "tools": ["draft_quote", "draft_invoice"],
        "action_types": ["send_quote", "send_invoice"],
    },
    {
        "key": "collections",
        "name": "Collections",
        "blurb": "Chases what is owed, escalating each time.",
        "tools": ["chase_payment"],
        "action_types": ["send_payment_chase"],
    },
]


def _status(conn: Conn, user_id: str, now: datetime, upcoming: list[dict]) -> dict:
    status = dashboard.status(conn, user_id=user_id, day_start=start_of_day())
    cap = status["daily_cap"]
    next_task = upcoming[0] if upcoming else None
    return {
        "now": now.isoformat(),
        "pending_approvals": status["pending_approvals"],
        "sending": status["sending"],
        "running": status["running"],
        "spent_today_usd": round(status["spent_today"], 4),
        "daily_cap_usd": DEFAULT_DAILY_CAP_USD if cap is None else cap,
        "next_task": (
            {
                "kind": next_task["kind"],
                "due_at": next_task["due_at"],
                "reason": (next_task.get("payload") or {}).get("reason"),
            }
            if next_task
            else None
        ),
        "pending_tasks": status["pending_tasks"],
        "name": status["name"],
        # connected, lapsed, or none for no mailbox
        "mailbox": status["mailbox"],
    }


def summary(user_id: str) -> dict:
    """What the app's frame shows on every page: the counts beside the pages'
    names, spend against the cap, and the marks on the clock."""
    with connection() as conn:
        now = clock_now(user_id, conn)
        upcoming = tasks.upcoming(conn, user_id=user_id, limit=1)
        week = timedelta(days=BAND_DAYS)
        return (
            _status(conn, user_id, now, upcoming)
            | today.counts(conn, user_id=user_id, now=now)
            | {
                "moments": today.moments(
                    conn, user_id=user_id, now=now, since=now - week, until=now + week,
                    limit=BAND_MARKS,
                )
            }
        )


def _cost_series(conn: Conn, user_id: str) -> list[dict]:
    """Daily model spend for the last two weeks, zero-filled.

    Zero-filling matters: without it a quiet day is simply absent and the
    chart silently compresses time, which makes a sporadic week look like
    a busy one.
    """
    start = start_of_day() - timedelta(days=COST_WINDOW_DAYS - 1)
    per_day = dashboard.daily_costs(conn, user_id=user_id, since=start)
    days = ((start + timedelta(days=offset)).date().isoformat() for offset in range(COST_WINDOW_DAYS))
    return [{"day": day, "usd": round(per_day.get(day, 0.0), 6)} for day in days]


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _workflow_lanes(figures: dict, usage: list[dict]) -> list[dict]:
    """Turn the pipeline's totals into the four lanes the UI shows.

    Counting only `agent_event.tool_name` was the obvious implementation
    and it was wrong: work started from a screen (onboarding,
    the Opportunities buttons) calls the tool functions directly rather
    than through the orchestrator, so it writes no tool_call event. The
    dashboard cheerfully reported "0 of 4 workflows have run" seconds
    after sourcing 67 postings, which is the single most damaging thing a
    status board can do -- be confidently wrong about something the user
    just watched happen.

    So each lane is measured by what it actually produced, and the event
    log only supplies cost and timing on top.
    """
    by_tool = {row["tool_name"]: row for row in usage}
    opportunities, scored = figures["opportunities"], figures["scored"]
    quotes, invoices = figures["quotes"], figures["invoices_issued"]

    # What each lane has to show for itself, in its own units.
    produced = {
        "sourcing": (
            opportunities,
            f"{scored} of {opportunities} scored" if opportunities else None,
        ),
        "pitch": (
            figures["pitched"],
            f"{figures['pitched']} pitched" if figures["pitched"] else None,
        ),
        "quote": (
            quotes + invoices,
            ", ".join(
                _plural(count, noun)
                for count, noun in ((quotes, "quote"), (invoices, "invoice"))
                if count
            )
            or None,
        ),
        "collections": (
            figures["invoices_chased"],
            f"{_plural(figures['reminders'], 'reminder')} sent"
            if figures["invoices_chased"]
            else None,
        ),
    }

    lanes = []
    for spec in WORKFLOWS:
        waiting = sum(figures["pending_by_type"].get(a, 0) for a in spec["action_types"])
        calls = [by_tool[tool] for tool in spec["tools"] if tool in by_tool]
        count, detail = produced[spec["key"]]

        if waiting:
            state, tone = f"{waiting} awaiting approval", "pending"
        elif detail:
            state, tone = detail, "done"
        else:
            state, tone = "not run yet", "idle"

        lanes.append(
            {
                "key": spec["key"],
                "name": spec["name"],
                "blurb": spec["blurb"],
                "tools": spec["tools"],
                "state": state,
                "tone": tone,
                "waiting": waiting,
                "last_at": max((row["last_at"] for row in calls), default=None),
                "produced": count,
                "calls": sum(row["calls"] for row in calls),
                "cost_usd": round(sum(row["cost_usd"] for row in calls), 4),
            }
        )
    return lanes


def overview(user_id: str) -> dict:
    """Everything the dashboard renders, read on one connection."""
    with connection() as conn:
        now = clock_now(user_id, conn)
        scheduled = tasks.upcoming(conn, user_id=user_id, limit=SCHEDULED_ITEMS)
        status = _status(conn, user_id, now, scheduled)
        figures = dashboard.figures(conn, user_id=user_id, now=now)
        runs = dashboard.recent_runs(conn, user_id=user_id, window=RUN_WINDOW, show=RECENT_RUNS)
        usage = dashboard.tool_usage(conn, user_id=user_id, window=EVENT_WINDOW)
        events = dashboard.activity(conn, user_id=user_id, limit=ACTIVITY_ITEMS)
        cost_series = _cost_series(conn, user_id)

    counted = runs[0] if runs else {"total": 0, "completed": 0, "finished": 0}
    days_to_paid = figures["avg_days_to_paid"]

    return {
        "summary": status,
        "metrics": {
            "opportunities_scored": figures["scored"],
            "opportunities_strong": figures["strong"],
            "opportunities_total": figures["opportunities"],
            "pending_approvals": status["pending_approvals"],
            "quotes_out": figures["quotes_sent"],
            "quotes_accepted": figures["quotes_accepted"],
            "outstanding_usd": round(figures["outstanding"], 2),
            "collected_usd": round(figures["collected"], 2),
            "overdue_count": figures["overdue"],
            # None rather than zero when nothing has been paid yet.
            "avg_days_to_paid": None if days_to_paid is None else round(days_to_paid, 1),
        },
        "runs": {
            "total": counted["total"],
            "success_rate": (
                round(counted["completed"] / counted["finished"], 4)
                if counted["finished"]
                else None
            ),
            "last_at": runs[0]["started_at"] if runs else None,
            "recent": [
                {k: v for k, v in run.items() if k not in ("total", "completed", "finished")}
                for run in runs
            ],
        },
        "workflows": _workflow_lanes(figures, usage),
        "activity": [
            {
                "id": event["id"],
                "run_id": event["run_id"],
                "kind": event["kind"],
                "tool": event["tool_name"],
                "text": event.get("rationale") or event.get("tool_name") or event["kind"],
                "cost_usd": event["cost_usd"] or None,
                "at": event["created_at"],
            }
            for event in events
        ],
        "cost_series": cost_series,
        "scheduled": [
            {
                "kind": task["kind"],
                "subject_type": task["subject_type"],
                "due_at": task["due_at"],
                "reason": (task.get("payload") or {}).get("reason"),
            }
            for task in scheduled
        ],
    }
