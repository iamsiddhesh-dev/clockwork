"""Database access.

`transaction()` and `connection()` hand out a postgres connection from a pool.
Everything in `repo/` takes one as its first argument, so a caller decides
which writes belong together. Nothing outside `repo/` runs SQL, which
tests/test_data_access.py checks.

Every block runs in a scope, and a block with none is refused (`NoScope`):

- `as_user(id)`, and `bind_user(id)` for a signed-in request: the block is a
  transaction run as `clockwork_user` with that workspace's claims, so row
  level security hides every other workspace's rows even from a query that
  forgets its `where user_id` (db/015_row_level_security.sql).
- `as_service()`: the connecting role, which owns the tables and bypasses row
  level security. Only for what spans workspaces or reaches past them: the
  scheduler finding due tasks, deleting a workspace with its sign-in.

A workspace still sees only its own rows twice over: every `repo` function
also requires `user_id`. See docs/adr/0007-row-level-security.md.

The pool is meant for Supabase's pooler in transaction mode (port 6543),
where each transaction may land on a different server connection. Anything
that outlives a transaction is therefore unsafe there: prepared statements
are switched off, and session settings, advisory session locks and LISTEN
must not be used. See docs/adr/0003-direct-postgres.md. That is why the role
and claims are set with `set_config(..., true)`, which ends with the
transaction, and never for the session.
"""

import json
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Iterator
from uuid import UUID

from psycopg import Connection, sql
from psycopg.pq import TransactionStatus
from psycopg.rows import DictRow, dict_row
from psycopg.types.datetime import TimestamptzLoader
from psycopg.types.numeric import FloatLoader
from psycopg.types.string import TextLoader
from psycopg_pool import ConnectionPool

from .config import settings

Conn = Connection[DictRow]

#: Per process. Serverless instances each open their own pool, so this is
#: multiplied by however many are warm; the pooler absorbs that.
POOL_MAX = 5
#: How long a request waits for a free connection before failing.
POOL_TIMEOUT_SECONDS = 10
#: A connection used more recently than this is handed out untested.
CHECK_AFTER_IDLE_SECONDS = 5.0
#: The role a workspace's blocks run as. Row level security applies to it.
WORKSPACE_ROLE = "clockwork_user"

_SERVICE = "service"
#: The current block's scope: a workspace id, `_SERVICE`, or None for none.
_scope: ContextVar[str | None] = ContextVar("clockwork_db_scope", default=None)


class NoScope(RuntimeError):
    """A database block was opened outside `as_user` and `as_service`."""

    def __init__(self) -> None:
        super().__init__(
            "no database scope: wrap the block in db.as_user(user_id), or "
            "db.as_service() for work that spans workspaces"
        )


@contextmanager
def as_user(user_id: str) -> Iterator[None]:
    """Blocks inside run as this workspace, under row level security."""
    token = _scope.set(str(UUID(str(user_id))))
    try:
        yield
    finally:
        _scope.reset(token)


@contextmanager
def as_service() -> Iterator[None]:
    """Blocks inside run as the table owner and see every workspace."""
    token = _scope.set(_SERVICE)
    try:
        yield
    finally:
        _scope.reset(token)


def bind_user(user_id: str) -> None:
    """`as_user` for the rest of the current request.

    For the api's sign-in dependency, which sets the scope for the route that
    runs after it and cannot wrap it in a `with`. Each request runs in its own
    task, with its own copy of the scope, so this ends with the request.
    """
    _scope.set(str(UUID(str(user_id))))


class _IsoTimestampLoader(TimestamptzLoader):
    def load(self, data: Any) -> Any:
        value: datetime = super().load(data)
        return value.astimezone(timezone.utc).isoformat()


def _configure(conn: Connection[Any]) -> None:
    """Hand back rows that can go to the browser as they are: ids as strings,
    timestamps as ISO strings, numerics as floats."""
    conn.adapters.register_loader("uuid", TextLoader)
    conn.adapters.register_loader("numeric", FloatLoader)
    conn.adapters.register_loader("timestamptz", _IsoTimestampLoader)
    _mark_used(conn, time.time())


def _mark_used(conn: Connection[Any], at: float) -> None:
    setattr(conn, "_used_at", at)


def _check_if_idle(conn: Connection[Any]) -> None:
    """Test a connection only when it has sat unused for a while.

    The test is a round trip, and a request takes a connection more than once.
    A serverless instance is frozen between requests and may wake up holding
    sockets the other end closed long ago, which is the case this covers. Wall
    clock, because the monotonic one need not advance while an instance is
    frozen.
    """
    if time.time() - getattr(conn, "_used_at", 0.0) >= CHECK_AFTER_IDLE_SECONDS:
        ConnectionPool.check_connection(conn)


@lru_cache(maxsize=1)
def get_pool() -> ConnectionPool[Conn]:
    return ConnectionPool(
        settings.database_url,
        kwargs={
            "autocommit": True,
            "row_factory": dict_row,
            "prepare_threshold": None,  # no prepared statements, see above
            "connect_timeout": 10,
        },
        # Nothing held open while idle.
        min_size=0,
        max_size=POOL_MAX,
        max_idle=60,
        check=_check_if_idle,
        configure=_configure,
        timeout=POOL_TIMEOUT_SECONDS,
        open=True,
    )


def close_pool() -> None:
    """Close the pool if this process ever opened one."""
    if get_pool.cache_info().currsize:
        get_pool().close()
        get_pool.cache_clear()


def _workspace_start(user_id: str) -> sql.Composed:
    """BEGIN, the role and the claims, in one message and one round trip.

    No parameters, so psycopg sends it as a simple query, which may hold
    several statements. The id is a UUID by now and goes in as a quoted
    literal.
    """
    claims = json.dumps({"sub": user_id, "role": "authenticated"})
    return sql.SQL(
        "begin; select set_config('role', {}, true), set_config('request.jwt.claims', {}, true)"
    ).format(sql.Literal(WORKSPACE_ROLE), sql.Literal(claims))


def _end(conn: Conn, ok: bool) -> None:
    # A statement that failed and was caught inside the block leaves the
    # transaction aborted, and COMMIT would then roll back without a word.
    aborted = conn.info.transaction_status == TransactionStatus.INERROR
    conn.execute("commit" if ok and not aborted else "rollback")
    if ok and aborted:
        raise RuntimeError("a statement failed inside the block, so nothing in it was saved")


@contextmanager
def _open(*, atomic: bool) -> Iterator[Conn]:
    scope = _scope.get()
    if scope is None:
        raise NoScope()
    with get_pool().connection() as conn:
        try:
            if scope == _SERVICE:
                if atomic:
                    with conn.transaction():
                        yield conn
                else:
                    yield conn
            else:
                conn.execute(_workspace_start(scope))
                try:
                    yield conn
                except BaseException:
                    try:
                        _end(conn, ok=False)
                    except Exception:
                        pass  # the connection is broken; the pool will see to it
                    raise
                _end(conn, ok=True)
        except BaseException:
            _mark_used(conn, 0.0)  # something went wrong: test it next time
            raise
        _mark_used(conn, time.time())


def run_alone(user_id: str, statement: sql.Composable) -> list[dict]:
    """One statement as a workspace, in one round trip instead of three.

    BEGIN, the role and claims, the statement and COMMIT go as one message.
    For the check every signed-in request starts with. The statement takes
    no parameters, since a message with several statements cannot: values
    go in with `sql.Literal`. Returns the statement's rows.
    """
    message = sql.SQL("{}; {}; commit").format(
        _workspace_start(str(UUID(str(user_id)))), statement
    )
    with get_pool().connection() as conn:
        try:
            cursor = conn.execute(message)
            cursor.nextset()  # past BEGIN
            cursor.nextset()  # past the settings
            rows = cursor.fetchall()
        except BaseException:
            _mark_used(conn, 0.0)
            if conn.info.transaction_status == TransactionStatus.INERROR:
                try:
                    conn.execute("rollback")
                except Exception:
                    pass  # the connection is broken; the pool will see to it
            raise
        _mark_used(conn, time.time())
    return rows


@contextmanager
def connection() -> Iterator[Conn]:
    """For reads, and single statements.

    As a workspace this is a transaction anyway, because the role and claims
    last only as long as one: a read costs BEGIN and COMMIT on top of its
    own statements. As the service it is autocommit.
    """
    with _open(atomic=False) as conn:
        yield conn


@contextmanager
def transaction() -> Iterator[Conn]:
    """For writes that belong together: all commit, or an exception undoes all.

    Keep model calls and other network requests outside. Rows stay locked,
    and a pooled connection stays taken, until the block ends.
    """
    with _open(atomic=True) as conn:
        yield conn


def listen(channel: str) -> Connection[Any]:
    """A session of its own, outside the pool, LISTENing on `channel`.

    For the long-running worker. LISTEN lasts for the session, which the
    transaction pooler does not keep: give it a direct connection.
    """
    conn = Connection.connect(settings.database_url, autocommit=True, connect_timeout=10)
    try:
        conn.execute(sql.SQL("listen {}").format(sql.Identifier(channel)))
    except BaseException:
        conn.close()
        raise
    return conn
