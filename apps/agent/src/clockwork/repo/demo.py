"""Rows for the demo workspace (see clockwork/demo.py).

The demo writes states no route reaches directly, such as an invoice paid
last week, so it inserts rows as they are rather than going through the
routes' own writes.
"""

from uuid import uuid4

from psycopg import sql
from psycopg.types.json import Jsonb

from ..db import Conn

#: The only tables the demo writes. The name goes into the statement, so it
#: must come from this list and never from a caller's input.
TABLES = {"source", "opportunity", "thread", "message", "deal", "quote", "invoice"}

DEMO_CHANNEL = "demo_intake"
DEMO_SOURCE = "demo_intake"
DEMO_EXTERNAL_PREFIX = "demo:"


def add(
    conn: Conn,
    table: str,
    *,
    user_id: str,
    on_conflict: tuple[str, ...] = (),
    wait: bool = True,
    **values,
) -> str:
    """Insert one row and return its id.

    The id is made here unless given, so the insert need not be waited on:
    inside `conn.pipeline()` many of these go to the server in one round
    trip. With `on_conflict` naming a unique key, a row already there is
    brought up to date instead, keeping its own id, so that case waits for
    the id the server returns -- unless `wait` is False, for a caller that
    does not use the id.
    """
    if table not in TABLES:
        raise ValueError(f"the demo does not write {table}")
    values = {"id": str(uuid4()), "user_id": user_id, **values}
    columns = [sql.Identifier(name) for name in values]
    statement = sql.SQL("insert into {} ({}) values ({})").format(
        sql.Identifier(table),
        sql.SQL(", ").join(columns),
        sql.SQL(", ").join(sql.Placeholder() * len(values)),
    )
    params = [Jsonb(v) if isinstance(v, (dict, list)) else v for v in values.values()]
    if not on_conflict:
        conn.execute(statement, params)
        return values["id"]
    updates = [c for c in columns if c != sql.Identifier("id")]
    statement += sql.SQL(" on conflict ({}) do update set {} returning id").format(
        sql.SQL(", ").join(map(sql.Identifier, on_conflict)),
        sql.SQL(", ").join(sql.SQL("{0} = excluded.{0}").format(c) for c in updates),
    )
    cursor = conn.execute(statement, params)
    if not wait:
        return values["id"]
    row = cursor.fetchone()
    assert row is not None
    return str(row["id"])


def wipe(conn: Conn, *, user_id: str) -> int:
    """Remove only the demo's own rows, found by their marks. Deleting the
    demo threads takes their messages, deals, quotes and invoices. Returns
    how many threads went."""
    threads = conn.execute(
        "delete from thread where user_id = %s and channel = %s returning id",
        [user_id, DEMO_CHANNEL],
    ).fetchall()
    conn.execute(
        "delete from opportunity where user_id = %s and external_id like %s",
        [user_id, f"{DEMO_EXTERNAL_PREFIX}%"],
    )
    return len(threads)
