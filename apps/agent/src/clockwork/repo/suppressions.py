"""Addresses that asked not to get email (db/022_gmail.sql)."""

from ..db import Conn


def add(conn: Conn, *, user_id: str, email: str, reason: str) -> None:
    conn.execute(
        """
        insert into suppression (user_id, email, reason) values (%s, lower(%s), %s)
        on conflict (user_id, email) do nothing
        """,
        [user_id, email, reason],
    )


def includes(conn: Conn, *, user_id: str, email: str) -> bool:
    return conn.execute(
        "select 1 from suppression where user_id = %s and email = lower(%s)", [user_id, email]
    ).fetchone() is not None


def newest_first(conn: Conn, *, user_id: str) -> list[dict]:
    return conn.execute(
        "select id, email, reason, created_at from suppression where user_id = %s "
        "order by created_at desc, id limit 200",
        [user_id],
    ).fetchall()


def remove(conn: Conn, suppression_id: str, *, user_id: str) -> bool:
    return conn.execute(
        "delete from suppression where id = %s and user_id = %s", [suppression_id, user_id]
    ).rowcount > 0
