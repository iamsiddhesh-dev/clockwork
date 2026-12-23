"""SQL, one module per table or pair of tables that change together.

Rules every function here follows:

- `conn` first, from `db.transaction()` or `db.connection()`. Nothing here
  opens or commits a transaction; the caller decides what is atomic. The one
  exception, `accounts.visit`, returns a statement for `db.run_alone`.
- `user_id` is a required keyword and is part of the WHERE clause or the
  inserted row. A row in another workspace behaves as if it did not exist.
  The exceptions are the job queue's own upkeep, which serves every
  workspace (`repo/jobs.py` says which). tests/test_data_access.py holds
  the list.
- Row level security backs this up: as a workspace, postgres hides the other
  workspaces' rows even from a query with no `where` (see db.py).
- An update that matches nothing raises `NotFound`, so a transaction cannot
  commit with one of its steps silently skipped.

Locks: when a transaction needs several rows, take them in the order
idempotency key, job, approval, quote or invoice, thread, deal, task, outbox.
Two transactions that agree on the order cannot deadlock. The job comes early
because closing one that gave up then changes the approval it was for; a new
job, which nobody else can see yet, may be queued at any point.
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


def page(
    conn: Conn,
    *,
    table: str,
    where: str,
    order_by: str,
    params: dict[str, Any],
    limit: int,
    offset: int,
    columns: str = "*",
    join: str = "",
) -> tuple[list[dict], int]:
    """One page of a list, and how many rows the whole list holds.

    The total rides along with the rows, so a page costs one round trip. Only
    a page past the end needs a second, having no row to carry it.
    """
    count = f"select count(*) from {table} where {where}"
    rows = conn.execute(
        f"select {columns}, ({count}) as total_rows from {table} {join} "
        f"where {where} order by {order_by} limit %(limit)s offset %(offset)s",
        {**params, "limit": limit, "offset": offset},
    ).fetchall()
    if rows:
        total = rows[0]["total_rows"]
        for row in rows:
            del row["total_rows"]
        return rows, total
    if not offset:
        return rows, 0
    found = conn.execute(count, params).fetchone()
    assert found is not None
    return rows, found["count"]
