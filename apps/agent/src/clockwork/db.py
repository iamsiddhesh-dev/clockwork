"""Database access.

Two ways in, while the older one is being retired:

- `transaction()` and `connection()` hand out a postgres connection from a
  pool. Everything in `repo/` takes one as its first argument, so a caller
  decides which writes belong together.
- `get_client()` is the Supabase REST client. It sends one statement per
  request and cannot group them. Queries not yet in `repo/` still use it.

Both connect with a role that bypasses row level security. A workspace sees
only its own rows because every `repo` function requires `user_id`.

The pool is meant for Supabase's pooler in transaction mode (port 6543),
where each transaction may land on a different server connection. Anything
that outlives a transaction is therefore unsafe there: prepared statements
are switched off, and session settings, advisory session locks and LISTEN
must not be used. See docs/adr/0003-direct-postgres.md.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Iterator

from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg.types.datetime import TimestamptzLoader
from psycopg.types.numeric import FloatLoader
from psycopg.types.string import TextLoader
from psycopg_pool import ConnectionPool
from supabase import Client, create_client

from .config import settings

Conn = Connection[DictRow]

#: Per process. Serverless instances each open their own pool, so this is
#: multiplied by however many are warm; the pooler absorbs that.
POOL_MAX = 5
#: How long a request waits for a free connection before failing.
POOL_TIMEOUT_SECONDS = 10


class _IsoTimestampLoader(TimestamptzLoader):
    def load(self, data: Any) -> Any:
        value: datetime = super().load(data)
        return value.astimezone(timezone.utc).isoformat()


def _configure(conn: Connection[Any]) -> None:
    """Return the same python values the REST client does.

    Ids as strings, timestamps as ISO strings, numerics as floats. Rows from
    either path can then be used by the same code and sent to the browser
    unchanged.
    """
    conn.adapters.register_loader("uuid", TextLoader)
    conn.adapters.register_loader("numeric", FloatLoader)
    conn.adapters.register_loader("timestamptz", _IsoTimestampLoader)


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
        # Nothing held open while idle, and each connection is tested before
        # use: a serverless instance is frozen between requests and may wake
        # up holding sockets the other end closed long ago.
        min_size=0,
        max_size=POOL_MAX,
        max_idle=60,
        check=ConnectionPool.check_connection,
        configure=_configure,
        timeout=POOL_TIMEOUT_SECONDS,
        open=True,
    )


def close_pool() -> None:
    """Close the pool if this process ever opened one."""
    if get_pool.cache_info().currsize:
        get_pool().close()
        get_pool.cache_clear()


@contextmanager
def connection() -> Iterator[Conn]:
    """For a single statement, which postgres already makes atomic."""
    with get_pool().connection() as conn:
        yield conn


@contextmanager
def transaction() -> Iterator[Conn]:
    """For writes that belong together: all commit, or an exception undoes all.

    Keep model calls and other network requests outside. Rows stay locked,
    and a pooled connection stays taken, until the block ends.
    """
    with get_pool().connection() as conn, conn.transaction():
        yield conn


@lru_cache(maxsize=1)
def get_client() -> Client:
    return create_client(settings.supabase_url, settings.supabase_service_role_key)
