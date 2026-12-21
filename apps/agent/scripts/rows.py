"""Row inserts for the scripts that build their own data.

The api writes through repo/; these exist to set up states no route would
reach directly, such as a paid invoice from last month.
"""

from __future__ import annotations

from psycopg import sql
from psycopg.types.json import Jsonb


def insert(conn, table: str, *, on_conflict: tuple[str, ...] = (), **values) -> str:
    """Insert one row and return its id. With `on_conflict` naming a unique
    key, a row already there is brought up to date instead."""
    columns = [sql.Identifier(name) for name in values]
    statement = sql.SQL("insert into {} ({}) values ({})").format(
        sql.Identifier(table),
        sql.SQL(", ").join(columns),
        sql.SQL(", ").join(sql.Placeholder() * len(values)),
    )
    if on_conflict:
        statement += sql.SQL(" on conflict ({}) do update set {}").format(
            sql.SQL(", ").join(map(sql.Identifier, on_conflict)),
            sql.SQL(", ").join(sql.SQL("{0} = excluded.{0}").format(c) for c in columns),
        )
    statement += sql.SQL(" returning id")
    params = [Jsonb(v) if isinstance(v, (dict, list)) else v for v in values.values()]
    return str(conn.execute(statement, params).fetchone()["id"])
