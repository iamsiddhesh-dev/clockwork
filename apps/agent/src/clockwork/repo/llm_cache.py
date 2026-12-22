"""Model answers already paid for (db/021_llm_degradation.sql)."""

from typing import Any

from psycopg.types.json import Jsonb

from ..db import Conn


def find(
    conn: Conn, *, user_id: str, key: str, model_ids: list[str], max_age_days: int
) -> dict | None:
    """The stored answer and who wrote it, if one of these models did and it
    is recent enough."""
    return conn.execute(
        """
        select model_id, answer from llm_cache
        where user_id = %s and key = %s and model_id = any(%s)
          and created_at > now() - make_interval(days => %s)
        """,
        [user_id, key, model_ids, max_age_days],
    ).fetchone()


def store(conn: Conn, *, user_id: str, key: str, model_id: str, answer: Any) -> None:
    conn.execute(
        """
        insert into llm_cache (user_id, key, model_id, answer) values (%s, %s, %s, %s)
        on conflict (user_id, key) do update
        set model_id = excluded.model_id, answer = excluded.answer, created_at = now()
        """,
        [user_id, key, model_id, Jsonb(answer)],
    )


def forget_expired(conn: Conn, *, days: int, batch: int = 500) -> int:
    """Every workspace's, when called as the service (the worker's upkeep)."""
    return conn.execute(
        """
        delete from llm_cache where (user_id, key) in (
            select user_id, key from llm_cache
            where created_at < now() - make_interval(days => %s)
            limit %s
        )
        """,
        [days, batch],
    ).rowcount
