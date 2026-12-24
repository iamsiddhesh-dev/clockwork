"""The counts and sums behind the app chrome. Read only, added up by postgres."""

from datetime import datetime

from ..db import Conn


def status(conn: Conn, *, user_id: str, day_start: datetime) -> dict:
    """What the app chrome polls, in one statement."""
    row = conn.execute(
        """
        select
            (select count(*) from approval
             where user_id = %(user_id)s and status = 'pending') as pending_approvals,
            (select count(*) from approval
             where user_id = %(user_id)s and status in ('held', 'approved')) as sending,
            exists (select 1 from agent_run
                    where user_id = %(user_id)s and status = 'running') as running,
            (select count(*) from task
             where user_id = %(user_id)s and status = 'pending') as pending_tasks,
            (select coalesce(sum(cost_usd), 0) from token_ledger
             where user_id = %(user_id)s and created_at >= %(day_start)s) as spent_today,
            (select daily_spend_cap_usd from app_setting
             where user_id = %(user_id)s) as daily_cap,
            (select name from profile where user_id = %(user_id)s limit 1) as name,
            (select status from mailbox where user_id = %(user_id)s) as mailbox
        """,
        {"user_id": user_id, "day_start": day_start},
    ).fetchone()
    assert row is not None
    return row
