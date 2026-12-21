"""Workspaces. The account id is the Supabase auth user's id, and is what every
other table calls `user_id`."""

from ..db import Conn


def create(conn: Conn, *, user_id: str) -> bool:
    """Make the workspace if it is not there. True if this call made it."""
    row = conn.execute(
        "insert into account (id) values (%s) on conflict (id) do nothing returning id",
        [user_id],
    ).fetchone()
    return row is not None


def exists(conn: Conn, *, user_id: str) -> bool:
    return conn.execute("select 1 from account where id = %s", [user_id]).fetchone() is not None


def get(conn: Conn, *, user_id: str) -> dict | None:
    return conn.execute(
        "select id, created_at, last_seen_at from account where id = %s", [user_id]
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


def delete(conn: Conn, *, user_id: str) -> None:
    """The workspace, everything in it (by cascade), and its sign-in.

    Supabase's own foreign keys take the auth user's identities, sessions and
    refresh tokens with it.
    """
    conn.execute("delete from account where id = %s", [user_id])
    conn.execute("delete from auth.users where id = %s", [user_id])


def lock(conn: Conn, *, user_id: str) -> None:
    """Hold the workspace row until the transaction ends, so a second caller
    doing the same one-time setup waits and then sees it done."""
    conn.execute("select 1 from account where id = %s for update", [user_id])
