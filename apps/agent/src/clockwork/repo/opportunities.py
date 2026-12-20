"""Sourced job postings."""

from ..db import Conn
from . import one


def lock(conn: Conn, opportunity_id: str, *, user_id: str) -> dict:
    return one(
        conn,
        "select * from opportunity where id = %(id)s and user_id = %(user_id)s for update",
        {"id": opportunity_id, "user_id": user_id},
        what="opportunity", row_id=opportunity_id,
    )


def mark_pitched(conn: Conn, opportunity_id: str, *, user_id: str) -> None:
    one(
        conn,
        """
        update opportunity set status = 'pitched', updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": opportunity_id, "user_id": user_id},
        what="opportunity", row_id=opportunity_id,
    )


def mark_converted(conn: Conn, opportunity_id: str, *, user_id: str, deal_id: str) -> None:
    one(
        conn,
        """
        update opportunity set status = 'converted', deal_id = %(deal_id)s, updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {"id": opportunity_id, "user_id": user_id, "deal_id": deal_id},
        what="opportunity", row_id=opportunity_id,
    )
