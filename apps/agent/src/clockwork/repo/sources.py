"""The job feeds a workspace pulls from."""

from psycopg.types.json import Jsonb

from ..db import Conn


def list_all(conn: Conn, *, user_id: str) -> list[dict]:
    return conn.execute("select * from source where user_id = %s", [user_id]).fetchall()


def add(conn: Conn, *, user_id: str, sources: list[dict]) -> None:
    """Add the feeds a workspace does not have yet."""
    conn.execute(
        """
        insert into source (user_id, kind, name, config, enabled)
        select %(user_id)s, r.kind, r.name, r.config, r.enabled
        from jsonb_to_recordset(%(sources)s)
            as r(kind text, name text, config jsonb, enabled boolean)
        on conflict (user_id, kind) do nothing
        """,
        {"user_id": user_id, "sources": Jsonb(sources)},
    )


def record_fetch(conn: Conn, source_id: str, *, user_id: str, fetched_at: str) -> None:
    conn.execute(
        """
        update source set last_fetched_at = %s, last_error = null
        where id = %s and user_id = %s
        """,
        [fetched_at, source_id, user_id],
    )


def record_error(conn: Conn, source_id: str, *, user_id: str, error: str) -> None:
    conn.execute(
        "update source set last_error = %s where id = %s and user_id = %s",
        [error, source_id, user_id],
    )
