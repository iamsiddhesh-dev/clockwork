"""The freelancer's profile, one per workspace."""

from typing import Any

from psycopg.types.json import Jsonb

from ..db import Conn

#: What `save` may write. Column names in its SQL come from here and nowhere else.
COLUMNS = (
    "name", "title", "email", "skills", "years_experience", "min_project_budget",
    "availability_hours", "rates", "positioning", "voice_samples", "portfolio",
    "payment_terms", "timezone", "links",
)
JSON_COLUMNS = {"rates", "voice_samples", "portfolio", "links"}
#: Objects whose keys can be saved one at a time.
MERGED_COLUMNS = {"rates", "links"}


def get(conn: Conn, *, user_id: str) -> dict | None:
    return conn.execute(
        "select * from profile where user_id = %s limit 1", [user_id]
    ).fetchone()


def public_card(conn: Conn, *, user_id: str) -> dict | None:
    """Only what the public intake form shows a stranger."""
    return conn.execute(
        "select name, title, positioning from profile where user_id = %s limit 1", [user_id]
    ).fetchone()


def save(conn: Conn, *, user_id: str, fields: dict[str, Any], merge: bool = False) -> dict:
    """Update the profile, or create it. Call inside a transaction. With
    `merge`, a key of `rates` or `links` that is not given stays as it is."""
    columns = [c for c in COLUMNS if c in fields]
    values: dict[str, Any] = {
        c: Jsonb(fields[c]) if c in JSON_COLUMNS and fields[c] is not None else fields[c]
        for c in columns
    }
    values["user_id"] = user_id
    assignments = ", ".join(
        f"{c} = coalesce({c}, '{{}}'::jsonb) || %({c})s"
        if merge and c in MERGED_COLUMNS
        else f"{c} = %({c})s"
        for c in columns
    )
    row = conn.execute(
        f"update profile set {assignments}, updated_at = now() "
        "where user_id = %(user_id)s returning *",
        values,
    ).fetchone()
    if row is None:
        names = ", ".join(["user_id", *columns])
        marks = ", ".join(f"%({c})s" for c in ["user_id", *columns])
        row = conn.execute(
            f"insert into profile ({names}) values ({marks}) returning *", values
        ).fetchone()
    assert row is not None
    return row
