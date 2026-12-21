"""Substring matches for the header search box, one function per kind of thing.

`pattern` is an ILIKE pattern, already escaped by the caller.
"""

from ..db import Conn


def opportunities(conn: Conn, *, user_id: str, pattern: str, limit: int) -> list[dict]:
    return conn.execute(
        """
        select id, title, author, fit_score, status, link_status from opportunity
        where user_id = %(user_id)s
          and (title ilike %(pattern)s or body ilike %(pattern)s or author ilike %(pattern)s)
        order by created_at desc, id limit %(limit)s
        """,
        {"user_id": user_id, "pattern": pattern, "limit": limit},
    ).fetchall()


def threads(conn: Conn, *, user_id: str, pattern: str, limit: int) -> list[dict]:
    return conn.execute(
        """
        select id, contact_name, contact_email, channel from thread
        where user_id = %(user_id)s
          and (contact_name ilike %(pattern)s or contact_email ilike %(pattern)s)
        order by created_at desc, id limit %(limit)s
        """,
        {"user_id": user_id, "pattern": pattern, "limit": limit},
    ).fetchall()


def deals(conn: Conn, *, user_id: str, pattern: str, limit: int) -> list[dict]:
    return conn.execute(
        """
        select id, thread_id, intent, stage, estimated_value from deal
        where user_id = %(user_id)s
          and (intent ilike %(pattern)s or score_rationale ilike %(pattern)s)
        order by created_at desc, id limit %(limit)s
        """,
        {"user_id": user_id, "pattern": pattern, "limit": limit},
    ).fetchall()


def messages(conn: Conn, *, user_id: str, pattern: str, limit: int) -> list[dict]:
    return conn.execute(
        """
        select id, thread_id, body, direction from message
        where user_id = %(user_id)s and body ilike %(pattern)s
        order by sent_at desc, id limit %(limit)s
        """,
        {"user_id": user_id, "pattern": pattern, "limit": limit},
    ).fetchall()


def invoices(conn: Conn, *, user_id: str, pattern: str, limit: int) -> list[dict]:
    return conn.execute(
        """
        select id, number, amount, currency, status from invoice
        where user_id = %(user_id)s and number ilike %(pattern)s
        order by created_at desc, id limit %(limit)s
        """,
        {"user_id": user_id, "pattern": pattern, "limit": limit},
    ).fetchall()


def runs(conn: Conn, *, user_id: str, pattern: str, limit: int) -> list[dict]:
    return conn.execute(
        """
        select id, trigger_type, outcome, status from agent_run
        where user_id = %(user_id)s and outcome ilike %(pattern)s
        order by started_at desc, id limit %(limit)s
        """,
        {"user_id": user_id, "pattern": pattern, "limit": limit},
    ).fetchall()
