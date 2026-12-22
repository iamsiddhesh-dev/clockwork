"""The approval pattern, shared by every approval-gated tool.

An approval-gated tool never performs its side effect directly -- it writes
an `approval` row and returns "queued". A separate executor (see
`clockwork.executor`) performs the real side effect once a human clicks
approve in the Approval Inbox. Get this right once, reuse everywhere.
"""

from ..context import current_run_id, current_user_id
from ..db import Conn
from ..repo import approvals


class Refused(ValueError):
    """A draft the rules say not to make: the reason, fit to show a person."""


def create_approval(
    conn: Conn,
    *,
    action_type: str,
    risk: str,
    payload: dict,
    rationale: str,
    citations: list | None = None,
    state_diff: dict | None = None,
) -> str:
    """Queue an action for human approval. Returns the new approval id.

    Takes the caller's transaction, so a draft and the card that lets someone
    approve it are written together.

    Every approval card shows four things: what it will do (action_type +
    payload), why (rationale), what it read (citations into the source
    thread/messages), and what changes (state_diff) -- that's what makes
    this read as an employee reporting to you, not a chatbot guessing.
    """
    return approvals.create(
        conn,
        user_id=current_user_id(),
        run_id=current_run_id(),
        action_type=action_type,
        risk=risk,
        payload=payload,
        rationale=rationale,
        citations=citations or [],
        state_diff=state_diff or {},
    )["id"]
