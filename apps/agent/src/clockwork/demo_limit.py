"""What the public demo may ask of the free models in a day.

Anyone can start an anonymous demo workspace, and all of them draw on the same
free allowance as everyone else (docs/capacity.md). So a demo workspace has a
limit, and all of them together have one too: a limit on each alone would be
passed by starting another.

Counted where a model is called, not at the buttons: a check-in that came due,
the demo's fast-forward and a retried job all call one. The buttons also ask
first, so that someone out of requests is told at once. A workspace signed in
by email has no such limit. See docs/adr/0019-demo-limit.md.
"""

from contextlib import contextmanager
from typing import Any, Iterator

from fastapi import Depends, HTTPException

from .auth import get_current_user_id
from .db import as_service, as_user, connection
from .llm.providers import Budget
from .repo import accounts
from .repo import llm as llm_repo

#: Model requests a day, refilling as the day goes. Groq's two models allow 200
#: between them and a client's reply takes about six, so a visitor can try
#: about three and all visitors together about ten.
PER_WORKSPACE = 18
ALL_DEMOS = 60

#: The names these are kept under (db/019).
ALL = "demo/all"
PREFIX = "demo/workspace/"

MESSAGE = (
    "The demo has used its share of today's free model requests. "
    "It refills through the day, so try again later."
)


class DemoLimitReached(ValueError):
    """A ValueError, so that a tool which meets it says no quietly (loop.py)."""

    def __init__(self) -> None:
        super().__init__(MESSAGE)


def _budgets(user_id: str) -> tuple[Budget, ...]:
    return (
        Budget(PREFIX + user_id, requests_day=PER_WORKSPACE),
        Budget(ALL, requests_day=ALL_DEMOS),
    )


def _is_demo(user_id: str) -> bool:
    with as_user(user_id), connection() as conn:
        return accounts.is_anonymous(conn, user_id=user_id)


def _take(budget: Budget) -> bool:
    with as_service(), connection() as conn:
        return llm_repo.reserve(
            conn, budget=budget.name, limits=budget.limits(), day_zone=None,
            tokens=0, probe_seconds=0,
        )["granted"]


def _give_back(budgets: tuple[Budget, ...] | list[Budget]) -> None:
    with as_service(), connection() as conn:
        for budget in budgets:
            llm_repo.give_back(conn, budget=budget.name, limits=budget.limits())


@contextmanager
def request(user_id: str) -> Iterator[None]:
    """Around one model call. A demo workspace pays a request for it, and has
    it back if no model answered."""
    if not _is_demo(user_id):
        yield
        return
    taken: list[Budget] = []
    for budget in _budgets(user_id):
        if not _take(budget):
            _give_back(taken)
            raise DemoLimitReached()
        taken.append(budget)
    try:
        yield
    except BaseException:
        _give_back(taken)
        raise


class _Limited:
    def __init__(self, model: Any, user_id: str):
        self._model = model
        self._user_id = user_id

    def complete(self, messages: list[dict], **kw: Any) -> Any:
        with request(self._user_id):
            return self._model.complete(messages, **kw)


def limited(model: Any, user_id: str) -> Any:
    """`model`, with each call counted against the demo's limit."""
    return _Limited(model, user_id)


def room_for_demo(user_id: str = Depends(get_current_user_id)) -> None:
    """FastAPI dependency for a route that leads to a model call: 429 now, to a
    demo with no requests left, rather than a run that fails a moment later."""
    if not _is_demo(user_id):
        return
    names = [budget.name for budget in _budgets(user_id)]
    with as_service(), connection() as conn:
        spent = llm_repo.day_spent(conn, budgets=names)
    if spent:
        raise HTTPException(429, MESSAGE)
