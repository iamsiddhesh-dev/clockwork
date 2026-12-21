"""How the dashboard decides a workflow has done something.

A regression test for a bug that was visible on screen: the Overview
reported "0 of 4 workflows have run" seconds after sourcing 67 live
postings. The lanes counted `agent_event.tool_name`, but work started
from a screen calls the tool functions directly rather than through the
orchestrator, so it writes no tool_call event.

Being confidently wrong about something the user just watched happen is
the worst thing a status board can do, so the fixed behaviour is pinned
here: a lane is measured by what it *produced*.

The totals themselves are added up in SQL; tests/integration/test_reads.py
checks those against rows.
"""

import unittest

from clockwork.overview import _workflow_lanes


def lanes(usage=(), **figures):
    empty = dict.fromkeys(
        ("opportunities", "scored", "pitched", "quotes", "invoices_issued",
         "invoices_chased", "reminders"),
        0,
    ) | {"pending_by_type": {}}
    return {lane["key"]: lane for lane in _workflow_lanes(empty | figures, list(usage))}


class TestWorkflowLanes(unittest.TestCase):
    def test_a_fresh_workspace_has_nothing_running(self):
        for lane in lanes().values():
            self.assertEqual(lane["tone"], "idle")
            self.assertEqual(lane["state"], "not run yet")
            self.assertIsNone(lane["last_at"])

    def test_sourcing_counts_without_any_tool_event(self):
        """The actual bug. Sourcing ran, produced 67 rows, and logged no
        tool_call because it was started from a screen."""
        sourcing = lanes(opportunities=67, scored=10)["sourcing"]
        self.assertEqual(sourcing["tone"], "done")
        self.assertEqual(sourcing["state"], "10 of 67 scored")
        self.assertEqual(sourcing["produced"], 67)

    def test_singular_and_plural_read_correctly(self):
        self.assertEqual(lanes(quotes=1, invoices_issued=1)["quote"]["state"], "1 quote, 1 invoice")
        self.assertEqual(lanes(quotes=2)["quote"]["state"], "2 quotes")
        self.assertEqual(
            lanes(invoices_chased=1, reminders=1)["collections"]["state"], "1 reminder sent"
        )
        self.assertEqual(
            lanes(invoices_chased=2, reminders=3)["collections"]["state"], "3 reminders sent"
        )

    def test_waiting_on_a_human_outranks_having_produced(self):
        """What the user must act on beats what already happened."""
        quoting = lanes(quotes=1, pending_by_type={"send_quote": 1})["quote"]
        self.assertEqual(quoting["tone"], "pending")
        self.assertEqual(quoting["state"], "1 awaiting approval")

    def test_cost_and_calls_come_from_the_event_log(self):
        """Domain rows say whether a stage ran; the audit trail says what
        it cost. Both, not either."""
        usage = [
            {"tool_name": "draft_quote", "calls": 1, "cost_usd": 0.0012,
             "last_at": "2026-09-11T10:00:00+00:00"},
            {"tool_name": "draft_invoice", "calls": 2, "cost_usd": 0.0008,
             "last_at": "2026-09-11T10:01:00+00:00"},
        ]
        quoting = lanes(usage, quotes=1)["quote"]
        self.assertEqual(quoting["calls"], 3)
        self.assertEqual(quoting["cost_usd"], 0.002)
        self.assertEqual(quoting["last_at"], "2026-09-11T10:01:00+00:00")


if __name__ == "__main__":
    unittest.main()
