"""SQL, one module per table or pair of tables that change together.

Rules every function here follows:

- `conn` first, from `db.transaction()` or `db.connection()`. Nothing here
  opens or commits a transaction; the caller decides what is atomic.
- `user_id` is a required keyword and is part of the WHERE clause or the
  inserted row. A row in another workspace behaves as if it did not exist.
- An update that matches nothing raises `NotFound`, so a transaction cannot
  commit with one of its steps silently skipped.

Locks: when a transaction needs several rows, take them in the order
approval, quote or invoice, thread, deal, task. Two transactions that agree
on the order cannot deadlock.
"""

from typing import Any

from ..db import Conn


class NotFound(LookupError):
    """No such row in this workspace."""

    def __init__(self, what: str, row_id: str):
        super().__init__(f"{what} {row_id} not found")


def one(conn: Conn, query: str, params: dict[str, Any], *, what: str, row_id: str) -> dict:
    """The single row a statement returns, or NotFound."""
    row = conn.execute(query, params).fetchone()
    if row is None:
        raise NotFound(what, row_id)
    return row
