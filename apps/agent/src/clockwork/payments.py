"""Recording that a client paid, and taking that back.

Marking an invoice paid stops everything that would chase it: the deal is won,
the next payment check is cancelled, and reminders waiting or held are turned
down. What it stopped is kept on the invoice, so an undo restores that and
nothing else. A reminder comes back waiting for a yes, never held or sent: the
approval gate is not crossed on the strength of an earlier one.

Locks go job, then approval, then invoice, as everywhere (repo/__init__.py).
See docs/adr/0022-undo-paid.md.
"""

from datetime import datetime

from psycopg import Rollback

from . import decisions
from .db import Conn
from .repo import NotFound, approvals, deals, invoices, jobs, tasks


class Refused(Exception):
    """Why it cannot be done, fit to show a person."""


def mark_paid(conn: Conn, invoice_id: str, *, user_id: str) -> dict:
    """The money arrived. Asked twice, it changes nothing the second time."""
    invoice = _lock_with_reminders(conn, invoice_id, user_id=user_id)
    if invoice["status"] not in ("sent", "paid"):
        raise Refused(f"invoice is {invoice['status']!r}, not 'sent'")
    stopped = approvals.reject_pending_chases(conn, user_id=user_id, invoice_id=invoice_id)
    _call_off(conn, stopped, user_id)
    if invoice["status"] == "paid":
        return invoice

    deal = deals.get(conn, invoice["deal_id"], user_id=user_id)
    check = tasks.waiting(conn, user_id=user_id, kind="invoice_chase", subject_id=invoice_id)
    before = {
        "deal_stage": deal["stage"] if deal else None,
        "check": check and {"status": check["status"], "due_at": str(check["due_at"])},
        "reminders": [str(card["id"]) for card in stopped],
    }
    updated = invoices.mark_paid(conn, invoice_id, user_id=user_id, before=before)
    deals.set_stage(conn, invoice["deal_id"], user_id=user_id, stage="won")
    tasks.cancel_pending(conn, user_id=user_id, kind="invoice_chase", subject_id=invoice_id)
    return updated


def _lock_with_reminders(conn: Conn, invoice_id: str, *, user_id: str) -> dict:
    """The invoice, locked with each reminder still to be carried out and the
    job holding it.

    Which jobs those are is only known by looking, and a yes or a new reminder
    can land between the look and the lock. Locking what turned up then would
    be out of order, and could deadlock with the worker carrying it out. So
    the locks are let go, by going back to a savepoint, and taken again.
    Once the invoice is held nothing more can turn up: writing a reminder
    takes that lock first.
    """
    while True:
        with conn.transaction():
            held = {
                card["held_job"]
                for card in approvals.live_chases(conn, user_id=user_id, invoice_id=invoice_id)
                if card["held_job"]
            }
            for job_id in sorted(held):
                jobs.lock(conn, job_id, user_id=user_id)
            cards = approvals.live_chases(
                conn, user_id=user_id, invoice_id=invoice_id, lock=True
            )
            if {card["held_job"] for card in cards if card["held_job"]} <= held:
                invoice = invoices.lock(conn, invoice_id, user_id=user_id)
                now = approvals.live_chases(conn, user_id=user_id, invoice_id=invoice_id)
                if {card["id"] for card in now} <= {card["id"] for card in cards}:
                    return invoice
            raise Rollback()


def _call_off(conn: Conn, stopped: list[dict], user_id: str) -> None:
    for card in stopped:
        if card["held_job"]:
            decisions.call_off_held(
                conn, card, user_id=user_id, why="Not sent: the invoice was marked paid"
            )


def undo_paid(conn: Conn, invoice_id: str, *, user_id: str, paid_at: datetime) -> dict:
    """Take back the mark made at `paid_at`. Asked twice, it answers the same."""
    seen = invoices.get(conn, invoice_id, user_id=user_id)
    if seen is None:
        raise NotFound("invoice", invoice_id)
    reminders = (seen["before_paid"] or {}).get("reminders", [])
    # Their cards before the invoice.
    approvals.lock_many(conn, reminders, user_id=user_id)
    invoice = invoices.lock(conn, invoice_id, user_id=user_id)
    if invoice["status"] == "sent":
        return invoice
    if invoice["status"] != "paid":
        raise Refused(f"invoice is {invoice['status']!r}, not 'paid'")
    if datetime.fromisoformat(str(invoice["paid_at"])) != paid_at:
        raise Refused("It has been marked paid again since. Nothing was changed.")
    before = invoice["before_paid"]
    if not before:
        raise Refused("This one was marked paid before that could be taken back.")

    updated = invoices.unmark_paid(conn, invoice_id, user_id=user_id)
    _reopen_deal(conn, invoice["deal_id"], before["deal_stage"], user_id)
    check = before["check"]
    if check:
        tasks.restore(
            conn, user_id=user_id, kind="invoice_chase", subject_id=invoice_id,
            due_at=check["due_at"],
            # One already handed to a job may have found the invoice paid, or
            # be about to. Moved by a hair, it is a new firing whatever that
            # job goes on to do.
            fire_again=check["status"] == "running",
        )
    # The latest first: one invoice has one live reminder.
    for card_id in reversed(before["reminders"]):
        if not approvals.has_live_reminder(conn, user_id=user_id, invoice_id=invoice_id):
            approvals.mark_waiting(conn, card_id, user_id=user_id)
    return updated


def _reopen_deal(conn: Conn, deal_id: str, stage: str | None, user_id: str) -> None:
    """Back where it was, unless it has moved on or another payment holds it."""
    deal = deals.get(conn, deal_id, user_id=user_id)
    if not stage or not deal or deal["stage"] != "won":
        return
    if not invoices.any_paid(conn, deal_id, user_id=user_id):
        deals.set_stage(conn, deal_id, user_id=user_id, stage=stage)
