"""Counting the round trips a request makes to the database."""

from __future__ import annotations

from urllib.parse import urlparse

import httpx
import psycopg
from psycopg.pq import TransactionStatus

from clockwork.config import settings


class RoundTrips:
    """Counts while inside `with`. Read and reset `count` as you go.

    One exchange on a postgres connection is one round trip, so BEGIN, COMMIT
    and the pool's connection check all count. A commit or rollback with no
    transaction open sends nothing and does not.

    Requests to the Supabase REST API are counted too, which lets the scripts
    measure a build from before the move to a direct connection.
    """

    def __init__(self):
        self.count = 0

    def __enter__(self):
        rest_host = urlparse(getattr(settings, "supabase_url", "")).netloc
        send, wait = httpx.Client.send, psycopg.Connection.wait
        self._restore = (send, wait)

        def counting_send(client, request, *a, **kw):
            if rest_host and request.url.netloc.decode() == rest_host:
                self.count += 1
            return send(client, request, *a, **kw)

        def counting_wait(conn, gen, *a, **kw):
            ends_nothing = (
                gen.__name__ in ("_commit_gen", "_rollback_gen")
                and conn.pgconn.transaction_status == TransactionStatus.IDLE
            )
            if not ends_nothing:
                self.count += 1
            return wait(conn, gen, *a, **kw)

        httpx.Client.send, psycopg.Connection.wait = counting_send, counting_wait
        return self

    def __exit__(self, *exc):
        httpx.Client.send, psycopg.Connection.wait = self._restore
