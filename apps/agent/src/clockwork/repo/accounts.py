"""Workspaces. The account id is the Supabase auth user's id, and is what every
other table calls `user_id`."""

from psycopg import sql

from ..db import Conn


def create(conn: Conn, *, user_id: str, anonymous: bool) -> bool:
    """Make the workspace if it is not there. True if this call made it."""
    row = conn.execute(
        "insert into account (id, anonymous) values (%s, %s) "
        "on conflict (id) do nothing returning id",
        [user_id, anonymous],
    ).fetchone()
    return row is not None


def is_anonymous(conn: Conn, *, user_id: str) -> bool:
    """Whether this is a demo workspace, as of its last visit."""
    row = conn.execute("select anonymous from account where id = %s", [user_id]).fetchone()
    return bool(row and row["anonymous"])


def exists(conn: Conn, *, user_id: str) -> bool:
    return conn.execute("select 1 from account where id = %s", [user_id]).fetchone() is not None


def get(conn: Conn, *, user_id: str) -> dict | None:
    return conn.execute(
        "select id, created_at, last_seen_at from account where id = %s", [user_id]
    ).fetchone()


def visit(*, user_id: str, anonymous: bool) -> sql.Composed:
    """A row if the workspace exists, noting the visit and whether it is still
    a demo's.

    A statement for `db.run_alone` rather than a query on a connection: this
    runs before every signed-in request, and alone it costs one round trip
    where a block would cost three. Hence the id as a literal.

    `last_seen_at` is written only once it is over an hour old, or with
    `anonymous` when that changes. A write on every request makes a new row
    version for information nobody reads at that resolution.
    """
    return sql.SQL(
        """
        with touched as (
            update account set last_seen_at = now(), anonymous = {anonymous}
            where id = {id}
              and (last_seen_at < now() - interval '1 hour' or anonymous <> {anonymous})
        )
        select 1 as found from account where id = {id}
        """
    ).format(id=sql.Literal(user_id), anonymous=sql.Literal(anonymous))


def delete(conn: Conn, *, user_id: str) -> None:
    """The workspace, everything in it (by cascade), and its sign-in.

    Supabase's own foreign keys take the auth user's identities, sessions and
    refresh tokens with it.
    """
    conn.execute("delete from account where id = %s", [user_id])
    conn.execute("delete from auth.users where id = %s", [user_id])


def lock(conn: Conn, *, user_id: str) -> None:
    """Hold the workspace row until the transaction ends, so a second caller
    doing the same thing waits and then sees it done. `no key` so that rows
    can still be written that point at the workspace."""
    conn.execute("select 1 from account where id = %s for no key update", [user_id])
