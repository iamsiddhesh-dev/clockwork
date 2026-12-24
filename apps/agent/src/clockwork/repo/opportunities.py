"""Sourced job postings."""

from psycopg.types.json import Jsonb

from ..db import Conn
from . import one, page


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


def pitch_turned_down(conn: Conn, opportunity_id: str, *, user_id: str) -> None:
    """The lead is open to another pitch. One put aside or won stays as it is,
    and so does one that has another pitch."""
    conn.execute(
        """
        update opportunity o set updated_at = now(),
            status = case when o.fit_score is not null then 'scored' else 'new' end
        where o.id = %s and o.user_id = %s and o.status = 'pitched'
          and not exists (select 1 from approval a where a.user_id = o.user_id
                          and a.action_type = 'send_pitch' and a.status <> 'rejected'
                          and a.payload->>'opportunity_id' = o.id::text)
        """,
        [opportunity_id, user_id],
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


def get(conn: Conn, opportunity_id: str, *, user_id: str) -> dict | None:
    return conn.execute(
        "select * from opportunity where id = %s and user_id = %s", [opportunity_id, user_id]
    ).fetchone()


def upsert(conn: Conn, *, user_id: str, source_id: str, items: list[dict]) -> None:
    """Write one feed's postings, refreshing those already held.

    `fit_score` and `status` are left alone on refresh: fetching a posting
    again must not wipe a score already paid for, or bring back one the human
    dismissed.
    """
    conn.execute(
        """
        insert into opportunity
            (user_id, source_id, external_id, title, body, url, author, posted_at, raw)
        select %(user_id)s, %(source_id)s, r.external_id, r.title, r.body, r.url, r.author,
               r.posted_at, r.raw
        from jsonb_to_recordset(%(items)s)
            as r(external_id text, title text, body text, url text, author text,
                 posted_at timestamptz, raw jsonb)
        on conflict (user_id, external_id) do update
        set source_id = excluded.source_id, title = excluded.title, body = excluded.body,
            url = excluded.url, author = excluded.author, posted_at = excluded.posted_at,
            raw = excluded.raw, updated_at = now()
        """,
        {"user_id": user_id, "source_id": source_id, "items": Jsonb(items)},
    )


def best_first(
    conn: Conn,
    *,
    user_id: str,
    status: str | None,
    include_dismissed: bool,
    limit: int,
    offset: int,
) -> tuple[list[dict], int]:
    """A page of postings by fit, each with the deal it became, if any.

    `id` ends the sort: two postings with the same score and no date would
    otherwise be free to swap places between one page and the next.
    """
    where = "o.user_id = %(user_id)s"
    if status:
        where += " and o.status = %(status)s"
    elif not include_dismissed:
        where += " and o.status <> 'dismissed'"
    return page(
        conn,
        columns="""
            o.*, case when d.id is not null then
                jsonb_build_object('thread_id', d.thread_id, 'stage', d.stage) end as deal
        """,
        table="opportunity o",
        join="left join deal d on d.id = o.deal_id and d.user_id = o.user_id",
        where=where,
        order_by="o.fit_score desc nulls last, o.posted_at desc nulls last, o.id",
        params={"user_id": user_id, "status": status},
        limit=limit,
        offset=offset,
    )


def counts_by_source(conn: Conn, *, user_id: str) -> list[dict]:
    """Postings not dismissed, and how many are scored, per source."""
    return conn.execute(
        """
        select source_id, count(*) as total, count(fit_score) as scored from opportunity
        where user_id = %s and status <> 'dismissed' group by source_id
        """,
        [user_id],
    ).fetchall()


def dismiss(conn: Conn, opportunity_id: str, *, user_id: str) -> dict:
    return one(
        conn,
        """
        update opportunity set status = 'dismissed', updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning *
        """,
        {"id": opportunity_id, "user_id": user_id},
        what="opportunity", row_id=opportunity_id,
    )


def restore(conn: Conn, opportunity_id: str, *, user_id: str) -> dict:
    """Undo `dismiss`. What it was before follows from what is known about it."""
    row = lock(conn, opportunity_id, user_id=user_id)
    if row["status"] != "dismissed":
        return row
    return one(
        conn,
        """
        update opportunity o set updated_at = now(), status = case
            when o.deal_id is not null then 'converted'
            when exists (select 1 from approval a where a.user_id = o.user_id
                         and a.action_type = 'send_pitch' and a.status <> 'rejected'
                         and a.payload->>'opportunity_id' = o.id::text) then 'pitched'
            when o.fit_score is not null then 'scored'
            else 'new'
        end
        where o.id = %(id)s and o.user_id = %(user_id)s returning *
        """,
        {"id": opportunity_id, "user_id": user_id},
        what="opportunity", row_id=opportunity_id,
    )


def with_deal(conn: Conn, opportunity_id: str, *, user_id: str) -> dict | None:
    return conn.execute(
        """
        select o.*, case when d.id is not null then
            jsonb_build_object('thread_id', d.thread_id, 'stage', d.stage) end as deal
        from opportunity o
        left join deal d on d.id = o.deal_id and d.user_id = o.user_id
        where o.id = %s and o.user_id = %s
        """,
        [opportunity_id, user_id],
    ).fetchone()


def worth_a_pitch(conn: Conn, *, user_id: str) -> int:
    """Good fits nobody has written to, whose posting still stands."""
    row = conn.execute(
        """
        select count(*) as n from opportunity where user_id = %s and status = 'scored'
          and fit_score >= 70 and link_status not in ('closed', 'gone')
        """,
        [user_id],
    ).fetchone()
    assert row is not None
    return row["n"]


def thread_of(conn: Conn, opportunity_id: str, *, user_id: str) -> str | None:
    """The conversation an approved pitch opened."""
    row = conn.execute(
        """
        select d.thread_id from opportunity o
        join deal d on d.id = o.deal_id and d.user_id = o.user_id
        where o.id = %s and o.user_id = %s
        """,
        [opportunity_id, user_id],
    ).fetchone()
    return row["thread_id"] if row else None


def by_ids(conn: Conn, ids: list[str], *, user_id: str) -> list[dict]:
    """In the order asked for. Ids that are gone are left out."""
    return conn.execute(
        """
        select id, title, body, author, link_status, fit_score, fit_evidence, status
        from opportunity
        where user_id = %s and id = any(%s::uuid[])
        order by array_position(%s::uuid[], id)
        """,
        [user_id, ids, ids],
    ).fetchall()


def unscored(conn: Conn, *, user_id: str, limit: int) -> list[dict]:
    """Postings no model has scored, newest first. One placed by keyword
    (tools/sourcing.py) is still among them."""
    return conn.execute(
        """
        select id, title, body, author, link_status from opportunity
        where user_id = %s and (fit_score is null or fit_evidence->>'method' = 'keywords')
          and status <> 'dismissed'
        order by posted_at desc nulls last, id limit %s
        """,
        [user_id, limit],
    ).fetchall()


def save_score(
    conn: Conn,
    opportunity_id: str,
    *,
    user_id: str,
    score: int,
    rationale: str | None,
    evidence: dict,
) -> None:
    """Only a new lead becomes a scored one. What the person decided while the
    model was reading stands."""
    one(
        conn,
        """
        update opportunity
        set fit_score = %(score)s, fit_rationale = %(rationale)s, fit_evidence = %(evidence)s,
            status = case when status = 'new' then 'scored' else status end, updated_at = now()
        where id = %(id)s and user_id = %(user_id)s returning id
        """,
        {
            "id": opportunity_id, "user_id": user_id, "score": score, "rationale": rationale,
            "evidence": Jsonb(evidence),
        },
        what="opportunity", row_id=opportunity_id,
    )


def best_unpitched(conn: Conn, *, user_id: str, min_score: int, limit: int) -> list[dict]:
    return conn.execute(
        """
        select id, fit_score from opportunity
        where user_id = %s and status = 'scored' and fit_score >= %s
          and fit_evidence->>'method' is distinct from 'keywords'
        order by fit_score desc, id limit %s
        """,
        [user_id, min_score, limit],
    ).fetchall()


def links_to_check(conn: Conn, *, user_id: str, limit: int) -> list[dict]:
    """Never checked first, then the longest since."""
    return conn.execute(
        """
        select id, url, link_status, link_checked_at from opportunity
        where user_id = %s and status in ('new', 'scored') and url is not null
        order by link_checked_at nulls first, id limit %s
        """,
        [user_id, limit],
    ).fetchall()


def record_link_checks(
    conn: Conn, *, user_id: str, checks: list[dict], checked_at: str
) -> None:
    conn.execute(
        """
        update opportunity o
        set link_status = r.link_status, link_note = r.link_note,
            link_final_url = r.link_final_url, link_checked_at = %(checked_at)s
        from jsonb_to_recordset(%(checks)s)
            as r(id uuid, link_status text, link_note text, link_final_url text)
        where o.id = r.id and o.user_id = %(user_id)s
        """,
        {"user_id": user_id, "checks": Jsonb(checks), "checked_at": checked_at},
    )
