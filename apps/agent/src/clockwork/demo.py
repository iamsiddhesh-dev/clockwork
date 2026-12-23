"""The demo workspace: a fictional freelancer mid-way through a month.

"Try the demo" signs in anonymously and `POST /demo` fills that workspace
with these rows, so a visitor sees leads, quotes and an overdue invoice in
the first thirty seconds. `scripts/seed_demo.py` writes the same rows into
any workspace, for recordings.

**Every row is marked.** `deal.source` and `thread.channel` carry a `demo_`
prefix, opportunities get `external_id` starting `demo:`, and the profile is
a named fictional freelancer. Nothing here pretends to be live data.

What it does NOT fake: agent runs, agent events, token ledger rows and
approvals. Those are the audit trail -- claiming the agent did work it never
did would be exactly the dishonesty this project avoids. Run the real thing
once and those fill in properly.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .db import Conn
from .repo import profiles
from .repo.demo import DEMO_CHANNEL, DEMO_EXTERNAL_PREFIX, DEMO_SOURCE, add


def ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def ahead(days: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


PROFILE: dict[str, Any] = {
    "name": "Maya Okonkwo",
    "title": "Backend engineer · payments and billing",
    "email": "maya@okonkwo.dev",
    "skills": ["TypeScript", "Stripe Billing", "Postgres", "Node.js", "React"],
    "years_experience": 8,
    "rates": {"hourly": 95, "currency": "USD"},
    "min_project_budget": 3000,
    "availability_hours": 25,
    "payment_terms": "Net 14",
    "timezone": "Europe/Lisbon",
    "positioning": (
        "I rebuild billing and subscription systems for B2B SaaS teams — migrations off "
        "legacy processors, dunning and retry logic, proration edge cases. Usually brought "
        "in when invoicing has grown organically and quietly started losing money."
    ),
    "portfolio": [
        {
            "title": "Stripe Billing migration for a B2B SaaS",
            "summary": (
                "Migrated a legacy invoicing flow to Stripe Billing, cutting failed-payment "
                "churn by 40% and removing three weeks of manual reconciliation a quarter."
            ),
            "tags": ["stripe", "billing", "saas"],
        },
        {
            "title": "Dunning rebuild for a 40k-subscriber platform",
            "summary": (
                "Replaced a single retry-on-failure with a staged dunning ladder; recovered "
                "18% of previously written-off revenue in the first quarter."
            ),
            "tags": ["dunning", "retention"],
        },
    ],
    "voice_samples": [
        "Hi Sam — had a look at the repo. The retry logic is the bit I'd start with: right now a "
        "failed charge is retried once and then written off, which is where most of the leakage "
        "is. Happy to walk through what a staged ladder would look like."
    ],
}

# Three conversations at three different points in the spine, so the
# Money screen shows a quote out, an invoice overdue, and one paid.
THREADS: list[dict[str, Any]] = [
    {
        "key": "whitecliff",
        "read_days_ago": 6.0,  # before the last answer, so that one is unread
        "contact_name": "Priya Shah",
        "contact_email": "priya@whitecliff.example",
        "intent": "Stripe subscription billing migration",
        "stage": "qualified",
        "score": "hot",
        "score_rationale": (
            "Names the exact failed-payment problem in the portfolio, has a stated budget "
            "above the floor, and wants it inside a month."
        ),
        "estimated_value": 12000,
        "messages": [
            (
                "inbound",
                7.0,
                "Hi! We're a small SaaS company (about 200 customers) and our billing has grown "
                "organically on top of a processor we've outgrown. Failed payments just get "
                "written off. We'd like to move to Stripe Billing, ideally within a month. "
                "Budget is around $12k. Is that something you take on?",
            ),
            (
                "outbound",
                6.8,
                "Thanks for reaching out — that is close to exactly the migration I did for a "
                "B2B SaaS last year, where cleaning up failed payments cut churn by 40%.\n\n"
                "Two things before I can price it properly: how are subscriptions modelled "
                "today (fixed plans, usage, or a mix), and is there anything currently reading "
                "the invoice data downstream — accounting, a CRM?",
            ),
            (
                "inbound",
                5.2,
                "Mostly fixed plans with two usage add-ons. Invoices get exported to Xero once "
                "a month by hand, which is honestly part of why we want this fixed.",
            ),
        ],
    },
    {
        "key": "halden",
        "read_days_ago": 33.0,
        "contact_name": "Morgan Lee",
        "contact_email": "morgan@halden.example",
        "intent": "Billing audit and dunning rebuild",
        "stage": "quoted",
        "score": "warm",
        "score_rationale": "Smaller scope than usual but squarely in the dunning work she has done before.",
        "estimated_value": 4750,
        "messages": [
            (
                "inbound",
                34.0,
                "We run a design agency and our client invoicing is still in spreadsheets. We'd "
                "like recurring retainer billing in Stripe. Around $5k budget.",
            ),
            (
                "outbound",
                33.5,
                "That is a clean piece of work and I can scope it tightly. Quote to follow.",
            ),
        ],
        "quote": {
            "status": "accepted",
            "line_items": [
                ("Stripe integration setup and API configuration", 10, "hour", 95),
                ("Recurring retainer billing (plans, proration, webhooks)", 8, "hour", 95),
                ("Spreadsheet migration and mapping", 12, "hour", 95),
                ("Testing, QA and handover", 20, "hour", 95),
            ],
            "timeline": "3 weeks from kickoff",
            "sent_days_ago": 32,
        },
        "invoice": {
            "number": "INV-0001",
            "status": "sent",
            "issued_days_ago": 28,
            "due_days_ago": 14,
            "chase_count": 2,
            "last_chased_days_ago": 6,
        },
    },
    {
        "key": "nordlys",
        "read_days_ago": 63.0,
        "contact_name": "Jonas Berg",
        "contact_email": "jonas@nordlys.example",
        "intent": "Checkout rebuild and retry logic",
        "stage": "won",
        "score": "hot",
        "score_rationale": "Direct match to the dunning rebuild in the portfolio.",
        "estimated_value": 7400,
        "messages": [
            ("inbound", 72.0, "Our checkout drops about 8% of cards on first attempt. Can you help?"),
            ("outbound", 71.5, "Yes — that is usually retry timing rather than the cards. Quote attached."),
            ("inbound", 64.0, "Approved, let's go."),
        ],
        "quote": {
            "status": "accepted",
            "line_items": [
                ("Checkout retry and dunning rebuild", 60, "hour", 95),
                ("Instrumentation and reporting", 18, "hour", 95),
            ],
            "timeline": "5 weeks",
            "sent_days_ago": 66,
        },
        "invoice": {
            "number": "INV-0002",
            "status": "paid",
            "issued_days_ago": 30,
            "due_days_ago": 16,
            "paid_days_ago": 12,
            "chase_count": 1,
            "last_chased_days_ago": 15,
        },
    },
]

# Cached postings, so the Opportunities screen has something to show
# without three job boards having to be up.
OPPORTUNITIES: list[dict[str, Any]] = [
    {
        "external_id": f"{DEMO_EXTERNAL_PREFIX}hn-billing-migration",
        "title": "Stripe Billing migration for a B2B SaaS",
        "author": "whitecliff_eng",
        "url": "https://news.ycombinator.com/item?id=1",
        "body": (
            "We're looking for a contractor to move our subscription billing off a legacy "
            "processor and onto Stripe Billing. Proration and dunning are the hard parts. "
            "Roughly 6 weeks, budget in the low five figures."
        ),
        "fit_score": 86,
        "fit_rationale": (
            "Near-exact match to the invoicing migration in the portfolio: same processor "
            "story, same failed-payment problem, same subscription shape."
        ),
        "fit_evidence": {
            "evidence": [
                "Migrated a legacy invoicing flow to Stripe Billing, cutting failed-payment churn by 40%",
                "Portfolio lists dunning and proration work explicitly",
            ],
            "concerns": ["Timeline is tight against 25 hours a week"],
        },
        "status": "scored",
        "link_status": "live",
        "link_note": "resolved and still open",
    },
    {
        "external_id": f"{DEMO_EXTERNAL_PREFIX}remotive-payments-react",
        "title": "Contract React engineer, payments team",
        "author": "Nordlys",
        "url": "https://remotive.com/remote-jobs/demo-1",
        "body": "Six-month contract on our payments squad. React and TypeScript, some Node.",
        "fit_score": 74,
        "fit_rationale": "Payments-adjacent front-end at the right seniority; six-month term fits stated availability.",
        "fit_evidence": {
            "evidence": ["TypeScript and React both listed", "Payments domain match"],
            "concerns": ["More front-end than the billing work she usually takes"],
        },
        "status": "scored",
        "link_status": "live",
        "link_note": "resolved and still open",
    },
    {
        "external_id": f"{DEMO_EXTERNAL_PREFIX}remoteok-analytics",
        "title": "Subscription analytics dashboard build",
        "author": "Kestrel Labs",
        "url": "https://remoteok.com/remote-jobs/demo-2",
        "body": "Build a churn and MRR dashboard. Mostly charting work on top of an existing API.",
        "fit_score": 38,
        "fit_rationale": "Relevant domain, but the brief is charting with no billing logic — thin evidence in the portfolio.",
        "fit_evidence": {
            "evidence": ["Subscription domain familiarity"],
            "concerns": ["No billing logic at all", "Stated budget is under her floor"],
        },
        "status": "scored",
        "link_status": "live",
        "link_note": "resolved and still open",
    },
    {
        "external_id": f"{DEMO_EXTERNAL_PREFIX}hn-filled-role",
        "title": "Senior Platform Engineer (contract)",
        "author": "closed_co",
        "url": "https://news.ycombinator.com/item?id=2",
        "body": "Contract platform role, 3 months, remote.",
        "fit_score": 61,
        "fit_rationale": "Reasonable stack overlap, but the posting is no longer open.",
        "fit_evidence": {"evidence": ["Postgres and Node overlap"], "concerns": []},
        "status": "scored",
        # The one dead posting, so the Opportunities screen demonstrates
        # the refusal rather than only claiming it happens.
        "link_status": "gone",
        "link_note": "the comment was deleted",
    },
]


def price(line_items: list[tuple[str, float, str, float]]) -> tuple[list[dict], float]:
    rows, total = [], 0.0
    for description, quantity, unit, unit_price in line_items:
        amount = round(quantity * unit_price, 2)
        rows.append(
            {
                "description": description,
                "quantity": quantity,
                "unit": unit,
                "unit_price": unit_price,
                "amount": amount,
            }
        )
        total += amount
    return rows, round(total, 2)



def seed(conn: Conn, user_id: str) -> None:
    """Write the demo rows. Pipelined: the inserts go out together rather
    than each waiting for the last, about 30 round trips down to a few."""
    with conn.pipeline():
        _seed(conn, user_id)


def _seed(conn: Conn, user_id: str) -> None:
    profiles.save(conn, user_id=user_id, fields=PROFILE)

    source_id = add(
        conn, "source", on_conflict=("user_id", "kind"),
        user_id=user_id, kind="hacker_news", name="Hacker News", enabled=True,
    )

    for item in OPPORTUNITIES:
        add(
            conn, "opportunity", on_conflict=("user_id", "external_id"), wait=False,
            **item,
            user_id=user_id,
            source_id=source_id,
            posted_at=ago(3),
            link_checked_at=ago(0.1),
            raw={"seeded": True},
        )

    for spec in THREADS:
        thread_id = add(
            conn, "thread",
            user_id=user_id,
            contact_name=spec["contact_name"],
            contact_email=spec["contact_email"],
            channel=DEMO_CHANNEL,
            last_message_at=ago(spec["messages"][-1][1]),
            read_at=ago(spec["read_days_ago"]),
        )

        for direction, days, body in spec["messages"]:
            add(
                conn, "message",
                thread_id=thread_id, user_id=user_id, direction=direction, body=body,
                sent_at=ago(days),
                created_at=ago(days),
            )

        deal_id = add(
            conn, "deal",
            user_id=user_id,
            thread_id=thread_id,
            intent=spec["intent"],
            stage=spec["stage"],
            score=spec["score"],
            score_rationale=spec["score_rationale"],
            estimated_value=spec["estimated_value"],
            source=DEMO_SOURCE,
        )

        quote_spec = spec.get("quote")
        quote_id = None
        if quote_spec:
            line_items, total = price(quote_spec["line_items"])
            quote_id = add(
                conn, "quote",
                user_id=user_id,
                deal_id=deal_id,
                currency="USD",
                line_items=line_items,
                subtotal=total,
                total=total,
                timeline=quote_spec["timeline"],
                payment_terms="Net 14",
                status=quote_spec["status"],
                sent_at=ago(quote_spec["sent_days_ago"]),
                decided_at=ago(quote_spec["sent_days_ago"] - 2),
                valid_until=ahead(4),
            )

        invoice_spec = spec.get("invoice")
        if invoice_spec:
            line_items, total = price(quote_spec["line_items"])  # type: ignore[index]
            add(
                conn, "invoice",
                user_id=user_id,
                deal_id=deal_id,
                quote_id=quote_id,
                number=invoice_spec["number"],
                currency="USD",
                amount=total,
                line_items=line_items,
                payment_terms="Net 14",
                status=invoice_spec["status"],
                issued_at=ago(invoice_spec["issued_days_ago"]),
                due_at=ago(invoice_spec["due_days_ago"]),
                paid_at=(
                    ago(invoice_spec["paid_days_ago"]) if "paid_days_ago" in invoice_spec else None
                ),
                chase_count=invoice_spec["chase_count"],
                last_chased_at=ago(invoice_spec["last_chased_days_ago"]),
            )
