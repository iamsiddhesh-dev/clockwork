"""An agent run's transcript, a message a row (db/020_agent_steps.sql)."""

from psycopg.types.json import Jsonb

from ..db import Conn


def of_run(conn: Conn, run_id: str, *, user_id: str) -> list[dict]:
    return conn.execute(
        """
        select step, message, tokens from agent_step
        where run_id = %s and user_id = %s order by step
        """,
        [run_id, user_id],
    ).fetchall()


def add(
    conn: Conn, run_id: str, *, user_id: str, step: int, job_id: str | None,
    message: dict, tokens: int,
) -> bool:
    """Take step `step` of the run. False if it has been taken."""
    return conn.execute(
        """
        insert into agent_step (run_id, step, user_id, job_id, message, tokens)
        values (%s, %s, %s, %s, %s, %s)
        on conflict (run_id, step) do nothing
        """,
        [run_id, step, user_id, job_id, Jsonb(message), tokens],
    ).rowcount == 1


def run_begun_by(conn: Conn, job_id: str, *, user_id: str) -> str | None:
    """The agent run an earlier attempt at this job began."""
    row = conn.execute(
        """
        select run_id from agent_step where job_id = %s and user_id = %s and step = 0
        order by created_at desc limit 1
        """,
        [job_id, user_id],
    ).fetchone()
    return row["run_id"] if row else None
