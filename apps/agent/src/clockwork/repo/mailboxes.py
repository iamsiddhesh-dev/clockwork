"""The Gmail account a workspace sends from (db/022_gmail.sql).

`refresh_token` is encrypted before it gets here (mailbox.py) and is only
returned by `grant` and `lock`, so nothing that lists or shows a mailbox
carries it.
"""

from ..db import Conn

SHOWN = "email, status, daily_cap, connected_at, checked_at"

#: Letters that count towards a day: sent in the last 24 hours, or being sent.
#: One that failed did not go out.
_COUNTED = """
    from outbox where user_id = %(user_id)s and transport = 'gmail'
      and sending_at > now() - interval '24 hours' and status in ('pending', 'sent')
"""


def get(conn: Conn, *, user_id: str) -> dict | None:
    return conn.execute(
        f"""
        select {SHOWN}, (select count(*) {_COUNTED}) as sent_today,
               reply.at as last_reply_at, reply.name as last_reply_from,
               letter.at as last_letter_at, letter.name as last_letter_to
        from mailbox
        left join lateral (
            select m.sent_at as at, coalesce(t.contact_name, m.sender) as name
            from message m join thread t on t.id = m.thread_id and t.user_id = m.user_id
            where m.user_id = %(user_id)s and m.gmail_message_id is not null
            order by m.sent_at desc limit 1
        ) reply on true
        left join lateral (
            select o.sent_at as at, coalesce(t.contact_name, o.to_email) as name
            from outbox o left join message m on m.id = o.message_id and m.user_id = o.user_id
            left join thread t on t.id = m.thread_id and t.user_id = o.user_id
            where o.user_id = %(user_id)s and o.status = 'sent' and o.transport = 'gmail'
            order by o.sent_at desc limit 1
        ) letter on true
        where mailbox.user_id = %(user_id)s
        """,
        {"user_id": user_id},
    ).fetchone()


def grant(conn: Conn, *, user_id: str) -> str | None:
    """The encrypted refresh token."""
    row = conn.execute(
        "select refresh_token from mailbox where user_id = %s", [user_id]
    ).fetchone()
    return row["refresh_token"] if row else None


def lock(conn: Conn, *, user_id: str) -> dict | None:
    """The mailbox, held until the transaction ends: two letters counted
    against the day's cap at once must not both be the last one."""
    return conn.execute(
        "select * from mailbox where user_id = %s for no key update", [user_id]
    ).fetchone()


def save(conn: Conn, *, user_id: str, email: str, refresh_token: str) -> None:
    conn.execute(
        """
        insert into mailbox (user_id, email, refresh_token) values (%s, %s, %s)
        on conflict (user_id) do update
        set email = excluded.email, refresh_token = excluded.refresh_token,
            status = 'connected', connected_at = now(), check_queued_at = null,
            -- another account's cursor means nothing in this one
            history_id = case when mailbox.email = excluded.email then mailbox.history_id end
        """,
        [user_id, email, refresh_token],
    )


def to_check(conn: Conn, *, user_id: str) -> dict | None:
    return conn.execute("select * from mailbox where user_id = %s", [user_id]).fetchone()


def checked(conn: Conn, *, user_id: str, refresh_token: str, history_id: str) -> None:
    """How far the mailbox has been read. Not saved over a reconnect that
    happened meanwhile."""
    conn.execute(
        """
        update mailbox set history_id = %s, checked_at = now()
        where user_id = %s and refresh_token = %s
        """,
        [history_id, user_id, refresh_token],
    )


def check_queued(conn: Conn, *, user_id: str) -> None:
    """One is on its way, so the schedule need not queue another."""
    conn.execute("update mailbox set check_queued_at = now() where user_id = %s", [user_id])


def mark_lapsed(conn: Conn, *, user_id: str, refresh_token: str) -> None:
    """Google refused this token. Not one saved since: a reconnect may land
    while an attempt with the old token is failing."""
    conn.execute(
        "update mailbox set status = 'lapsed' where user_id = %s and refresh_token = %s",
        [user_id, refresh_token],
    )


def remove(conn: Conn, *, user_id: str) -> None:
    conn.execute("delete from mailbox where user_id = %s", [user_id])


def seconds_until_room(conn: Conn, *, user_id: str, cap: int, letter_id: str) -> float | None:
    """How long until fewer than `cap` letters were sent in the last 24
    hours, or None if there is room now. `letter_id` itself is not counted:
    an earlier attempt already took its place. Hold `lock` first."""
    row = conn.execute(
        f"""
        select extract(epoch from sending_at + interval '24 hours' - now())::float as wait
        {_COUNTED} and id <> %(letter_id)s
        order by sending_at desc offset %(cap)s - 1 limit 1
        """,
        {"user_id": user_id, "cap": cap, "letter_id": letter_id},
    ).fetchone()
    return row["wait"] if row else None
