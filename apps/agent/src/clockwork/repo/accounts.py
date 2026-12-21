"""Workspaces. The account id is what every other table calls `user_id`."""

from ..db import Conn


def create(conn: Conn) -> str:
    row = conn.execute("insert into account default values returning id").fetchone()
    assert row is not None
    return row["id"]


def get(conn: Conn, *, user_id: str) -> dict | None:
    return conn.execute(
        "select id, email, created_at, last_seen_at from account where id = %s", [user_id]
    ).fetchone()


def visit(conn: Conn, *, user_id: str) -> bool:
    """Whether the workspace exists, noting the visit.

    `last_seen_at` is written only once it is over an hour old. This runs
    before every request, and a write on each one makes a new row version for
    information nobody reads at that resolution.
    """
    row = conn.execute(
        """
        with touched as (
            update account set last_seen_at = now()
            where id = %(user_id)s and last_seen_at < now() - interval '1 hour'
        )
        select 1 as found from account where id = %(user_id)s
        """,
        {"user_id": user_id},
    ).fetchone()
    return row is not None


def find_by_email(conn: Conn, email: str) -> str | None:
    """The workspace holding an address, compared the way the unique index on
    lower(email) compares it."""
    row = conn.execute(
        "select id from account where lower(email) = lower(%s)", [email]
    ).fetchone()
    return row["id"] if row else None


def set_email(conn: Conn, *, user_id: str, email: str) -> None:
    conn.execute("update account set email = %s where id = %s", [email, user_id])


def delete(conn: Conn, *, user_id: str) -> None:
    conn.execute("delete from account where id = %s", [user_id])
