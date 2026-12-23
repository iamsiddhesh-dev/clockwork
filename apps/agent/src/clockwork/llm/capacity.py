"""Reserve a share of a free allowance before a call, settle up after it.

The counts live in postgres (db/019_llm_capacity.sql), because every instance
spends the same allowance. They belong to no workspace, hence `as_service`.
"""

import logging
from dataclasses import dataclass

import psycopg

from ..context import current_spending
from ..db import as_service, connection
from ..repo import llm as llm_repo
from .client import REQUEST_TIMEOUT_SECONDS, Reply
from .errors import ProviderError
from .providers import Budget

logger = logging.getLogger("clockwork.llm")

#: The share of a day's allowance each kind of work leaves behind, so that a
#: scoring run cannot spend what a reply needs. Of a hundred requests a day, a
#: check-in stops with 10 left (about three answers to a client) and bulk
#: scoring with 30 (about ten). Choices, not measurements.
KEEP_BACK = {"waiting": 0.0, "scheduled": 0.1, "batch": 0.3}

#: Outages in a row that open the breaker. One is not enough: gemini answers
#: 503 now and then in the middle of a run of good replies.
TRIP_AFTER = 3
#: For how long, the first time. It doubles while the provider stays down.
OPEN_SECONDS = 30
#: How long the one call let through may take before another may try.
PROBE_SECONDS = REQUEST_TIMEOUT_SECONDS + 5


@dataclass(frozen=True)
class Grant:
    granted: bool
    wait_seconds: float  # until it could be granted; infinite if never
    reason: str | None
    tokens: int  # reserved
    probe: bool  # the one call let through while the breaker is open


def reserve(budget: Budget, tokens: int) -> Grant:
    with as_service(), connection() as conn:
        row = llm_repo.reserve(
            conn, budget=budget.name, limits=budget.limits(), day_zone=budget.day_zone,
            tokens=tokens, probe_seconds=PROBE_SECONDS, keep=KEEP_BACK[current_spending()],
            refusal="llm.skipped",
        )
    return Grant(tokens=tokens, **row)


def answered(budget: Budget, grant: Grant, reply: Reply) -> None:
    used = reply.input_tokens + reply.output_tokens
    # A reply that does not say what it used is taken to have used it all.
    _settle(
        budget, grant, outcome="llm.served",
        tokens=grant.tokens - used if used else 0, observed=reply.observed,
    )


def failed(budget: Budget, grant: Grant, error: ProviderError) -> None:
    # Turned away at the door, it cost nothing. Anything else may have:
    # gemini counts a request that it answers with a 503.
    unspent = error.kind in ("limited", "too_large")
    _settle(
        budget, grant, outcome=f"llm.{error.kind}",
        requests=1 if unspent else 0,
        tokens=grant.tokens if unspent else 0,
        observed=error.observed,
        block_seconds=error.retry_after,
        outage=error.outage,
        # A timeout costs a job a minute and a half, and a bad key will not
        # mend itself, so neither gets three chances.
        trip=TRIP_AFTER if error.kind == "down" else 1,
    )


def _settle(
    budget: Budget,
    grant: Grant,
    *,
    outcome: str,
    requests: int = 0,
    tokens: int = 0,
    observed: dict,
    block_seconds: float = 0.0,
    outage: bool = False,
    trip: int = TRIP_AFTER,
) -> None:
    try:
        with as_service(), connection() as conn:
            llm_repo.settle(
                conn, budget=budget.name, limits=budget.limits(), day_zone=budget.day_zone,
                requests=requests, tokens=tokens, observed=observed, block_seconds=block_seconds,
                failed=outage, probe=grant.probe, trip=trip, open_seconds=OPEN_SECONDS,
                outcome=outcome,
            )
    except psycopg.Error:
        # The reply is paid for, and worth more than the count. What was
        # reserved stays spent and refills with time.
        logger.exception("could not settle %s", budget.name)
