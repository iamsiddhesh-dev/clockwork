"""What the read routes and the plain writes return, pinned at the http surface."""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from tests.integration.base import DatabaseTest


def ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def ahead(**delta) -> str:
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


class ReadTest(DatabaseTest):
    def get(self, path: str, **kw):
        response = self.call("GET", path, **kw)
        self.assertEqual(response.status_code, 200, f"{path} {response.text}")
        return response

    def run_row(self, user: str, **values) -> str:
        return self.insert("agent_run", user_id=user, trigger_type="manual", **values)

    def event(self, user: str, run: str, **values) -> str:
        values = {"seq": 1, "kind": "decision"} | values
        return self.insert("agent_event", user_id=user, run_id=run, **values)

    def ledger(self, user: str, cost: float, **values) -> str:
        return self.insert(
            "token_ledger", user_id=user, role="writer", model_id="m", cost_usd=cost, **values
        )

    def task(self, user: str, kind: str, due_at: str, **values) -> str:
        values = {"subject_type": "thread", "subject_id": str(uuid.uuid4())} | values
        return self.insert("task", user_id=user, kind=kind, due_at=due_at, **values)

    def opportunity(self, user: str, **values) -> str:
        values = {"external_id": str(uuid.uuid4())} | values
        return self.insert("opportunity", user_id=user, **values)


class DashboardTest(ReadTest):
    def populate(self, user: str) -> None:
        """One of everything the dashboard counts, with known totals."""
        _, deal = self.conversation(user)
        self.quote(user, deal, status="sent")
        self.quote(user, deal, status="accepted")
        self.quote(user, deal, status="draft")
        self.invoice(user, deal, number="INV-1", amount=100.25, status="sent", due_at=ago(days=1))
        self.invoice(user, deal, number="INV-2", amount=200, status="sent", due_at=ahead(days=9),
                     chase_count=2)
        self.invoice(user, deal, number="INV-3", amount=50.5, status="paid", chase_count=1,
                     issued_at=ago(days=10), paid_at=ago(days=6, hours=12))
        self.invoice(user, deal, number="INV-4", amount=25, status="paid",
                     issued_at=ago(days=8), paid_at=ago(days=2))
        self.invoice(user, deal, number="INV-5", amount=999, status="draft")

        self.opportunity(user, fit_score=80, status="scored")
        self.opportunity(user, fit_score=59, status="pitched")
        self.opportunity(user, fit_score=60, status="converted")
        self.opportunity(user, status="new")
        self.opportunity(user, status="dismissed")

        self.approval(user, "send_quote")
        self.approval(user, "send_payment_chase")
        self.insert("approval", user_id=user, action_type="send_pitch", risk="medium",
                    status="executed")

        for n in range(44):
            self.run_row(user, status="completed", started_at=ago(hours=50 + n), total_cost_usd=0)
        self.failed = self.run_row(user, status="failed", started_at=ago(hours=2))
        self.newest = self.run_row(
            user, status="running", started_at=ago(hours=1), outcome="working"
        )

        self.event(user, self.newest, seq=1, kind="tool_call", tool_name="score_fit",
                   cost_usd=0.0012, created_at=ago(minutes=30))
        self.event(user, self.newest, seq=2, kind="model_call", tool_name="score_fit",
                   cost_usd=0.0008, created_at=ago(minutes=20), rationale="scored two")
        for n in range(8):
            self.event(user, self.newest, seq=3 + n, created_at=ago(minutes=19 - n),
                       rationale=f"step {n}")

        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        self.today = today.date().isoformat()
        self.ledger(user, 0.25, run_id=self.newest)
        self.ledger(user, 0.125)
        self.ledger(user, 0.5, created_at=(today - timedelta(hours=1)).isoformat())
        self.ledger(user, 4.0, created_at=(today - timedelta(days=30)).isoformat())
        self.app_setting(user, daily_spend_cap_usd=2.5)

        self.task(user, "quote_chase", ahead(days=2), payload={"reason": "second"})
        self.task(user, "follow_up", ahead(days=1), payload={"reason": "first"})
        self.task(user, "invoice_chase", ahead(days=3))
        self.task(user, "follow_up", ahead(days=4))
        self.task(user, "follow_up", ahead(days=5))
        self.task(user, "follow_up", ago(days=5), status="done")

    def test_summary(self):
        self.populate(self.me)
        self.populate(self.other)
        body = self.get("/summary").json()
        self.assertEqual(body["pending_approvals"], 2)
        self.assertTrue(body["running"])
        self.assertEqual(body["spent_today_usd"], 0.375)
        self.assertEqual(body["daily_cap_usd"], 2.5)
        self.assertEqual(body["pending_tasks"], 5)
        self.assertEqual(body["next_task"]["kind"], "follow_up")
        self.assertEqual(body["next_task"]["reason"], "first")
        datetime.fromisoformat(body["next_task"]["due_at"])
        datetime.fromisoformat(body["now"])

    def test_summary_of_an_empty_workspace(self):
        body = self.get("/summary").json()
        body.pop("now")
        self.assertEqual(
            body,
            {
                "pending_approvals": 0, "running": False, "spent_today_usd": 0,
                "daily_cap_usd": 5.0, "next_task": None, "pending_tasks": 0, "owner": False,
                "sending": 0, "unread": 0, "late": 0, "failed": 0, "moments": [],
                "name": None, "mailbox": None, "demo": False,
            },
        )

    def test_overview(self):
        self.populate(self.me)
        self.populate(self.other)
        body = self.get("/overview").json()
        self.assertEqual(body["summary"]["pending_approvals"], 2)
        self.assertEqual(
            body["metrics"],
            {
                "opportunities_scored": 3,
                "opportunities_strong": 2,
                "opportunities_total": 5,
                "pending_approvals": 2,
                "quotes_out": 1,
                "quotes_accepted": 1,
                "outstanding_usd": 300.25,
                "collected_usd": 75.5,
                "overdue_count": 1,
                # whole days per invoice (3 and 6), then averaged
                "avg_days_to_paid": 4.5,
            },
        )

    def test_overview_runs_activity_costs_and_schedule(self):
        self.populate(self.other)
        self.populate(self.me)
        body = self.get("/overview").json()

        runs = body["runs"]
        # The last 40 runs only: 38 completed and 1 failed have finished.
        self.assertEqual(runs["total"], 40)
        self.assertEqual(runs["success_rate"], round(38 / 39, 4))
        self.assertEqual([r["id"] for r in runs["recent"][:2]], [self.newest, self.failed])
        self.assertEqual(len(runs["recent"]), 5)
        self.assertEqual(
            set(runs["recent"][0]),
            {"id", "trigger_type", "status", "started_at", "outcome", "total_cost_usd"},
        )
        self.assertEqual(runs["last_at"], runs["recent"][0]["started_at"])

        activity = body["activity"]
        self.assertEqual([a["text"] for a in activity], [f"step {n}" for n in range(7, -1, -1)])
        self.assertEqual(
            set(activity[0]), {"id", "run_id", "kind", "tool", "text", "cost_usd", "at"}
        )
        self.assertIsNone(activity[0]["cost_usd"])

        series = body["cost_series"]
        self.assertEqual(len(series), 14)
        self.assertEqual(series[-1], {"day": self.today, "usd": 0.375})
        self.assertEqual(series[-2]["usd"], 0.5)
        self.assertEqual(sum(day["usd"] for day in series[:-2]), 0)

        self.assertEqual(
            [(t["kind"], t["reason"]) for t in body["scheduled"]],
            [("follow_up", "first"), ("quote_chase", "second"), ("invoice_chase", None),
             ("follow_up", None)],
        )
        self.assertEqual(set(body["scheduled"][0]), {"kind", "subject_type", "due_at", "reason"})

    def test_overview_workflow_lanes(self):
        self.populate(self.me)
        lanes = {lane["key"]: lane for lane in self.get("/overview").json()["workflows"]}

        sourcing = lanes["sourcing"]
        self.assertEqual((sourcing["state"], sourcing["tone"]), ("3 of 5 scored", "done"))
        self.assertEqual((sourcing["produced"], sourcing["calls"]), (5, 2))
        self.assertEqual(sourcing["cost_usd"], 0.002)
        self.assertIsNotNone(sourcing["last_at"])

        pitch = lanes["pitch"]
        self.assertEqual((pitch["state"], pitch["produced"], pitch["calls"]), ("2 pitched", 2, 0))
        self.assertIsNone(pitch["last_at"])

        quoting = lanes["quote"]
        self.assertEqual((quoting["state"], quoting["waiting"]), ("1 awaiting approval", 1))
        # three quotes, plus the four invoices that were sent or paid
        self.assertEqual(quoting["produced"], 7)

        collections = lanes["collections"]
        self.assertEqual(collections["produced"], 2)
        self.assertEqual(collections["state"], "1 awaiting approval")

    def test_overview_lane_text_without_anything_waiting(self):
        _, deal = self.conversation(self.me)
        self.quote(self.me, deal, status="sent")
        self.invoice(self.me, deal, status="sent", chase_count=3)
        lanes = {lane["key"]: lane for lane in self.get("/overview").json()["workflows"]}
        self.assertEqual(lanes["quote"]["state"], "1 quote, 1 invoice")
        self.assertEqual(lanes["collections"]["state"], "3 reminders sent")
        self.assertEqual(lanes["sourcing"]["state"], "not run yet")

    def test_overview_of_an_empty_workspace(self):
        body = self.get("/overview").json()
        self.assertEqual(body["runs"], {"total": 0, "success_rate": None, "last_at": None,
                                        "recent": []})
        self.assertIsNone(body["metrics"]["avg_days_to_paid"])
        self.assertEqual(body["metrics"]["outstanding_usd"], 0)
        self.assertEqual(body["activity"], [])
        self.assertEqual(body["scheduled"], [])

    def test_the_demo_clock_decides_what_is_overdue(self):
        _, deal = self.conversation(self.me)
        self.invoice(self.me, deal, status="sent", due_at=ahead(days=3))
        self.assertEqual(self.get("/overview").json()["metrics"]["overdue_count"], 0)
        self.app_setting(self.me, clock_offset_seconds=5 * 86400)
        self.assertEqual(self.get("/overview").json()["metrics"]["overdue_count"], 1)


class ListTest(ReadTest):
    def ids(self, response) -> list[str]:
        return [row["id"] for row in response.json()]

    def test_threads_are_paged_newest_message_first(self):
        old = self.insert("thread", user_id=self.me, last_message_at=ago(days=2))
        never = self.insert("thread", user_id=self.me)
        new = self.insert("thread", user_id=self.me, last_message_at=ago(days=1))
        self.insert("thread", user_id=self.other, last_message_at=ago(days=1))

        first = self.get("/threads?limit=2")
        self.assertEqual(self.ids(first), [new, old])
        self.assertEqual(first.headers["X-Total-Count"], "3")
        rest = self.get("/threads?limit=2&offset=2")
        self.assertEqual(self.ids(rest), [never])
        self.assertEqual(rest.headers["X-Total-Count"], "3")
        self.assertEqual(
            set(rest.json()[0]),
            {"id", "user_id", "contact_name", "contact_email", "channel", "status",
             "last_message_at", "created_at", "spam_reason", "read_at", "unread"},
        )

    def test_a_page_past_the_end_is_empty_but_keeps_the_total(self):
        self.run_row(self.me)
        page = self.get("/runs?offset=5")
        self.assertEqual(page.json(), [])
        self.assertEqual(page.headers["X-Total-Count"], "1")

    def test_runs_and_deals(self):
        older = self.run_row(self.me, started_at=ago(days=2))
        newer = self.run_row(self.me, started_at=ago(days=1))
        theirs = self.run_row(self.other)
        self.assertEqual(self.ids(self.get("/runs")), [newer, older])
        self.assertEqual(self.get(f"/runs/{older}").json()["id"], older)
        self.assertEqual(self.call("GET", f"/runs/{theirs}").status_code, 404)

        _, stale = self.conversation(self.me, updated_at=ago(days=2))
        _, fresh = self.conversation(self.me, updated_at=ago(days=1))
        self.conversation(self.other)
        deals = self.get("/deals")
        self.assertEqual(self.ids(deals), [fresh, stale])
        self.assertEqual(deals.headers["X-Total-Count"], "2")

    def test_thread_detail(self):
        thread, deal = self.conversation(self.me)
        second = self.insert("message", thread_id=thread, user_id=self.me, direction="outbound",
                             body="two", sent_at=ago(days=1))
        first = self.insert("message", thread_id=thread, user_id=self.me, direction="inbound",
                            body="one", sent_at=ago(days=2))
        body = self.get(f"/threads/{thread}").json()
        self.assertEqual(body["thread"]["id"], thread)
        self.assertEqual([m["id"] for m in body["messages"]], [first, second])
        self.assertEqual(body["deal"]["id"], deal)
        self.assertEqual(
            self.call("GET", f"/threads/{thread}", user=self.other).status_code, 404
        )
        lone = self.insert("thread", user_id=self.me)
        self.assertIsNone(self.get(f"/threads/{lone}").json()["deal"])

    def test_quotes_and_invoices_newest_first(self):
        _, deal = self.conversation(self.me)
        first = self.quote(self.me, deal, created_at=ago(days=2))
        second = self.quote(self.me, deal, created_at=ago(days=1))
        self.assertEqual(self.ids(self.get("/quotes")), [second, first])
        one = self.invoice(self.me, deal, number="A", created_at=ago(days=2))
        two = self.invoice(self.me, deal, number="B", created_at=ago(days=1))
        self.assertEqual(self.ids(self.get("/invoices")), [two, one])
        self.assertEqual(self.get("/invoices").json()[0]["amount"], 1200.5)
        self.assertEqual(self.get("/invoices", user=self.other).json(), [])

    def test_approvals_pending_and_decided(self):
        def card(status: str, **values) -> str:
            return self.insert("approval", user_id=self.me, action_type="send_email",
                               risk="medium", status=status, **values)

        late = card("pending", created_at=ago(days=1))
        early = card("pending", created_at=ago(days=2))
        rejected = card("rejected", decided_at=ago(days=2))
        executed = card("executed", decided_at=ago(days=1))
        undated = card("failed")
        leaving = card("approved", decided_at=ago(days=1))
        self.approval(self.other, "send_email")

        self.assertEqual(self.ids(self.get("/approvals")), [early, late])
        self.assertEqual(
            self.ids(self.get("/approvals?status=decided")), [executed, rejected, undated]
        )
        self.assertEqual(self.ids(self.get("/approvals?status=sending")), [leaving])
        self.assertEqual(self.call("GET", "/approvals?status=nope").status_code, 400)


class OpportunityRouteTest(ReadTest):
    def test_best_fit_first_with_the_deal_it_became(self):
        thread, deal = self.conversation(self.me, stage="quoted")
        unscored = self.opportunity(self.me)
        low = self.opportunity(self.me, fit_score=10, status="scored")
        high = self.opportunity(self.me, fit_score=90, status="converted", deal_id=deal)
        dismissed = self.opportunity(self.me, fit_score=99, status="dismissed")
        self.opportunity(self.other, fit_score=50)

        page = self.get("/opportunities")
        self.assertEqual([r["id"] for r in page.json()], [high, low, unscored])
        self.assertEqual(page.headers["X-Total-Count"], "3")
        self.assertEqual(page.json()[0]["deal"], {"thread_id": thread, "stage": "quoted"})
        self.assertIsNone(page.json()[1]["deal"])

        self.assertEqual(
            self.get("/opportunities?include_dismissed=true").json()[0]["id"], dismissed
        )
        only = self.get("/opportunities?status=scored")
        self.assertEqual([r["id"] for r in only.json()], [low])
        self.assertEqual(only.headers["X-Total-Count"], "1")

    def test_stats_count_everything_not_dismissed_by_source(self):
        sources = {s["kind"]: s["id"] for s in self.get("/sources").json()}
        self.assertEqual(set(sources), {"hacker_news", "remotive", "remoteok"})
        hn = sources["hacker_news"]
        self.opportunity(self.me, source_id=hn, fit_score=1)
        self.opportunity(self.me, source_id=hn)
        self.opportunity(self.me, source_id=hn, status="dismissed", fit_score=1)
        self.opportunity(self.me, source_id=sources["remotive"])
        self.opportunity(self.me)
        self.assertEqual(
            self.get("/opportunities/stats").json(),
            {
                "total": 4,
                "scored": 1,
                "to_score": 0,  # no profile to score against
                "worth": 0,  # nothing scores well enough to write to
                "by_source": {hn: 2, sources["remotive"]: 1, sources["remoteok"]: 0},
            },
        )
        # asked again, the same three sources rather than three more
        self.assertEqual(len(self.get("/sources").json()), 3)

    def to_score(self) -> int:
        return self.get("/opportunities/stats").json()["to_score"]

    def test_left_to_score_is_counted_past_the_page_on_screen(self):
        self.insert("profile", user_id=self.me, name="Sam", skills="{python}")
        for _ in range(10):  # a full first page, all of it scored
            self.opportunity(self.me, body="Python work", fit_score=50, status="scored")
        for _ in range(12):
            self.opportunity(self.me, body="Python work")
        self.opportunity(self.other, body="Python work")

        first = self.get("/opportunities?limit=10").json()
        self.assertTrue(all(row["fit_score"] is not None for row in first))
        self.assertEqual(self.to_score(), 12)

    def test_left_to_score_leaves_out_what_is_never_sent_to_the_model(self):
        self.insert(
            "profile", user_id=self.me, name="Sam", skills="{python}", min_project_budget=1000
        )
        self.opportunity(self.me, body="Python work")
        self.opportunity(self.me, body="Python work", link_status="gone")
        self.opportunity(self.me, body="Python work", link_status="closed")
        self.opportunity(self.me, body="Python work, budget: $200")
        self.opportunity(self.me, body="Line cook wanted")
        self.opportunity(self.me, body="Python work", status="dismissed")
        self.assertEqual(self.to_score(), 1)

    def test_dismiss(self):
        opp = self.opportunity(self.me)
        self.assertEqual(
            self.post(f"/opportunities/{opp}/dismiss", user=self.other).status_code, 404
        )
        response = self.post(f"/opportunities/{opp}/dismiss")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "dismissed")
        self.assertEqual(self.row("opportunity", id=opp)["status"], "dismissed")


class WorkspaceTest(ReadTest):
    def test_create_read_and_delete(self):
        user = str(uuid.uuid4())
        self.addCleanup(self.db.execute, "delete from account where id = %s", [user])
        self.db.execute("insert into auth.users (id) values (%s)", [user])
        self.assertEqual(self.call("GET", "/accounts/me", user=user).status_code, 401)

        made = self.post("/accounts", user=user).json()
        self.assertEqual(made, {"account_id": user, "created": True})
        self.assertEqual(self.post("/accounts", user=user).json()["created"], False)

        me = self.get("/accounts/me", user=user).json()
        self.assertEqual(set(me), {"id", "email", "anonymous", "created_at", "last_seen_at"})
        self.assertEqual((me["id"], me["email"], me["anonymous"]),
                         (user, "someone@example.com", False))

        self.insert("thread", user_id=user)
        self.assertEqual(self.call("DELETE", "/accounts/me", user=user).json(), {"deleted": True})
        self.assertEqual(self.rows("account", id=user), [])
        self.assertEqual(self.rows("thread", user_id=user), [])
        self.assertEqual(self.db.execute("select 1 from auth.users where id = %s", [user])
                         .fetchall(), [])
        self.assertEqual(self.call("GET", "/accounts/me", user=user).status_code, 401)

    def test_profile_save(self):
        self.assertIsNone(self.get("/profile").json())
        body = {"name": "Dana", "email": "dana@example.com", "skills": ["a", "b"],
                "rates": {"hourly": 90}, "portfolio": [{"title": "x"}], "voice_samples": ["hi"],
                "min_project_budget": 1500, "years_experience": 4}
        saved = self.call("PUT", "/profile", json=body)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["skills"], ["a", "b"])
        self.assertEqual(saved.json()["rates"], {"hourly": 90})
        self.assertEqual(saved.json()["min_project_budget"], 1500)
        self.assertEqual(self.get("/profile").json(), saved.json())

        again = self.call("PUT", "/profile", json={"name": "Dana Q"})
        self.assertEqual(again.json()["id"], saved.json()["id"])
        self.assertEqual(again.json()["skills"], [])
        self.assertEqual(len(self.rows("profile", user_id=self.me)), 1)

    def test_two_workspaces_can_give_clients_the_same_contact_email(self):
        """The profile email is what clients see, not a way in."""
        for user in (self.me, self.other):
            res = self.call("PUT", "/profile", user=user,
                            json={"name": "x", "email": "shared@example.com"})
            self.assertEqual(res.status_code, 200, res.text)

    def test_a_visit_is_noted_at_most_once_an_hour(self):
        def seen_after(age: str):
            self.db.execute(
                "update account set last_seen_at = now() - %s::interval where id = %s",
                [age, self.me],
            )
            before = self.row("account", id=self.me)["last_seen_at"]
            self.get("/clock")
            return before, self.row("account", id=self.me)["last_seen_at"]

        before, after = seen_after("10 minutes")
        self.assertEqual(after, before)
        before, after = seen_after("2 hours")
        self.assertGreater(after, before)

    def test_intake_details_are_public_and_minimal(self):
        self.assertEqual(self.http.get(f"/intake/{self.me}").status_code, 404)
        self.insert("profile", user_id=self.me, name="Dana", title="dev", positioning="p",
                    payment_terms="Net 7")
        self.assertEqual(
            self.http.get(f"/intake/{self.me}").json(),
            {"name": "Dana", "title": "dev", "positioning": "p"},
        )


class SearchTest(ReadTest):
    def test_every_kind_is_found_and_only_in_this_workspace(self):
        for user in (self.me, self.other):
            thread = self.insert("thread", user_id=user, contact_name="Zephyr Ltd",
                                 channel="email")
            deal = self.insert("deal", user_id=user, thread_id=thread, intent="zephyr rebuild")
            self.opportunity(user, title="Zephyr work", fit_score=70, author="zed")
            quiet = self.insert("thread", user_id=user, contact_name="Dana")
            self.insert("message", thread_id=quiet, user_id=user, direction="inbound",
                        body="about the zephyr   job")
            self.invoice(user, deal, number="ZEPHYR-1")
            self.run_row(user, outcome="Drafted for zephyr", status="completed")

        hits = self.get("/search?q=zephyr").json()["hits"]
        self.assertEqual(
            [h["kind"] for h in hits],
            ["opportunity", "thread", "deal", "message", "invoice", "run"],
        )
        by_kind = {h["kind"]: h for h in hits}
        self.assertEqual(by_kind["opportunity"]["meta"], "fit 70")
        self.assertEqual(by_kind["message"]["title"], "about the zephyr job")
        self.assertEqual(by_kind["invoice"]["title"], "ZEPHYR-1 — USD 1,200.50")

    def test_wildcards_and_punctuation_are_searched_literally(self):
        self.insert("thread", user_id=self.me, contact_name="100% Ltd")
        self.insert("thread", user_id=self.me, contact_name="100 Ltd")
        self.insert("thread", user_id=self.me, contact_name="Smith, (Jo)")
        for term, expected in (("0%", ["100% Ltd"]), ("h, (J", ["Smith, (Jo)"])):
            hits = self.get("/search", params={"q": term}).json()["hits"]
            self.assertEqual([h["title"] for h in hits], expected, term)

    def test_one_character_is_not_searched(self):
        self.assertEqual(self.get("/search?q=a").json()["hits"], [])


class EventStreamTest(ReadTest):
    def test_a_run_still_going_when_time_is_up_ends_without_one(self):
        run = self.run_row(self.me, status="running")
        self.event(self.me, run, seq=1, rationale="a")
        with patch("clockwork.api.STREAM_SECONDS", 0.6):
            response = self.call("GET", f"/runs/{run}/events")
        self.assertIn('"rationale": "a"', response.text)
        self.assertNotIn("event: run", response.text)

    def test_streams_a_finished_runs_events_in_order(self):
        run = self.run_row(self.me, status="completed")
        self.event(self.me, run, seq=2, rationale="b")
        self.event(self.me, run, seq=1, rationale="a")
        response = self.call("GET", f"/runs/{run}/events")
        self.assertEqual(response.status_code, 200)
        lines = [line for line in response.text.splitlines() if line.startswith("data: ")]
        self.assertEqual(len(lines), 3)
        self.assertIn('"rationale": "a"', lines[0])
        # and says it is over with the run itself
        self.assertIn("event: run\ndata: ", response.text)
        self.assertIn('"status": "completed"', lines[2])
        self.assertEqual(
            self.call("GET", f"/runs/{run}/events", user=self.other).status_code, 404
        )
