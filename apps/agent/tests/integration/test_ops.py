"""The ops page, the counts behind it, and the ids a job's log lines carry."""

import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from clockwork import ops, worker
from clockwork.config import settings
from clockwork.llm import capacity
from clockwork.llm.client import Reply
from clockwork.llm.errors import ProviderError
from clockwork.llm.providers import Budget
from clockwork.repo import ops as ops_repo
from tests.integration.base import DatabaseTest
from tests.logged import logged

WORDS = "dana@client.example says pay the invoice"


class OpsTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.db.execute("delete from ops_tally")
        owner = patch.object(settings, "owner_user_id", self.me)
        owner.start()
        self.addCleanup(owner.stop)

    def report(self) -> dict:
        res = self.call("GET", "/ops")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def job(self, user: str, kind: str = "ops_test", **values) -> str:
        return self.insert("job", user_id=user, kind=kind, **values)


class TestWhoMaySeeIt(OpsTest):
    def test_only_the_owner(self):
        self.assertEqual(self.call("GET", "/ops").status_code, 200)
        self.assertEqual(self.call("GET", "/ops", user=self.other).status_code, 404)
        self.assertEqual(self.http.get("/ops").status_code, 401)

    def test_nobody_when_no_owner_is_set(self):
        for unset in (None, "", "  "):
            with self.subTest(unset=unset), patch.object(settings, "owner_user_id", unset):
                self.assertEqual(self.call("GET", "/ops").status_code, 404)

    def test_the_web_is_told_whether_to_offer_it(self):
        self.assertTrue(self.call("GET", "/summary").json()["owner"])
        self.assertFalse(self.call("GET", "/summary", user=self.other).json()["owner"])


class TestWhatItCounts(OpsTest):
    def test_the_queue_of_every_workspace(self):
        past = datetime.now(timezone.utc) - timedelta(seconds=90)
        later = datetime.now(timezone.utc) + timedelta(hours=1)
        leased = {"status": "leased", "attempts": 1, "leased_at": past,
                  "lease_until": later}
        self.job(self.me, run_after=past)
        self.job(self.other, run_after=later)
        self.job(self.other, **leased)
        self.job(self.other, status="dead", attempts=1, last_error=f"ValueError: {WORDS}",
                 finished_at=datetime.now(timezone.utc))
        self.job(self.me, status="succeeded", attempts=1, finished_at=past)

        report = self.report()
        [line] = [q for q in report["queue"] if q["kind"] == "ops_test"]
        self.assertEqual(
            [line[k] for k in ("due", "later", "running", "dead")], [1, 1, 1, 1]
        )
        self.assertAlmostEqual(line["oldest_seconds"], 90, delta=30)
        [dead] = [d for d in report["dead"] if d["kind"] == "ops_test"]
        self.assertEqual(dead["error"], "ValueError")
        self.assertNotIn("dana", json.dumps(report))

    def test_job_lag_is_first_pickups_only(self):
        at = datetime.now(timezone.utc) - timedelta(minutes=5)

        def picked(seconds: float, **values):
            values = {"attempts": 1, "status": "succeeded", "run_after": at,
                      "leased_at": at + timedelta(seconds=seconds)} | values
            self.job(self.me, **values)

        with self.db.transaction(force_rollback=True):
            self.db.execute("delete from job")
            for seconds in (1, 2, 3):
                picked(seconds, priority=10)
            picked(40, priority=100)
            picked(500, priority=10, attempts=2)  # a retry
            picked(500, priority=10, status="dead")  # its run_after was moved
            waiting, background = ops_repo.lag(self.db, days=7, waiting_priority=10)
        self.assertEqual((waiting["waiting"], waiting["n"], waiting["p50"]), (True, 3, 2.0))
        self.assertAlmostEqual(waiting["p95"], 2.9)
        self.assertEqual((background["waiting"], background["n"], background["p50"]),
                         (False, 1, 40.0))

    def test_approval_times(self):
        at = datetime.now(timezone.utc) - timedelta(hours=1)
        with self.db.transaction(force_rollback=True):
            self.db.execute("delete from approval")
            for decide, send in ((10, None), (20, 2), (30, 4)):
                self.insert(
                    "approval", user_id=self.me, action_type="send_reply", risk="high",
                    status="rejected" if send is None else "executed", created_at=at,
                    decided_at=at + timedelta(seconds=decide),
                    executed_at=None if send is None else at + timedelta(seconds=decide + send),
                )
            self.insert("approval", user_id=self.other, action_type="send_reply", risk="high",
                        created_at=at)
            found = ops_repo.approval_latency(self.db, days=30)
        self.assertEqual(
            [found[k] for k in ("decided", "decide_p50", "sent", "send_p50", "pending")],
            [3, 20.0, 2, 3.0, 1],
        )
        self.assertAlmostEqual(found["oldest_pending_seconds"], 3600, delta=60)

    def test_what_came_of_each_model_call(self):
        name = f"groq/ops-{uuid.uuid4()}"
        budget = Budget(name, requests_minute=3, requests_day=3)
        self.addCleanup(self.db.execute, "delete from llm_budget where budget = %s", [name])
        reply = Reply("", [], "stop", 10, 10)

        capacity.answered(budget, capacity.reserve(budget, 0), reply)
        capacity.answered(budget, capacity.reserve(budget, 0), reply)
        # Refused by the provider: nothing spent, and a pause of no seconds.
        capacity.failed(budget, capacity.reserve(budget, 0),
                        ProviderError("429", kind="limited"))
        capacity.failed(budget, capacity.reserve(budget, 0),
                        ProviderError("503", kind="down"))
        self.assertFalse(capacity.reserve(budget, 0).granted)

        [line] = [c for c in self.report()["calls"] if c["budget"] == name]
        self.assertEqual(
            [line[k] for k in ("served", "limited", "failed", "skipped")], [2, 1, 1, 1]
        )
        self.assertEqual(line["limited_rate"], 0.25)
        self.assertEqual(line["served_share"], 1.0)
        [allowance] = [a for a in self.report()["allowances"] if a["budget"] == name]
        self.assertEqual(allowance["requests_day"], {"capacity": 3, "left": 0})

    def test_the_intake_form_s_limits_are_not_a_model(self):
        self.post(f"/intake/{self.me}", json={
            "contact_name": "Dana", "contact_email": "dana@client.example", "message": "hello",
        })
        report = self.report()
        self.assertEqual(report["calls"], [])
        self.assertEqual(
            [a for a in report["allowances"] if a["budget"].startswith("intake/")], []
        )

    def test_a_lease_that_ran_out_however_it_was_found(self):
        past = datetime.now(timezone.utc) - timedelta(seconds=5)
        dead = {"status": "leased", "attempts": 5, "leased_at": past, "lease_until": past}
        self.job(self.me, kind="check_mail", **dead)
        worker.drain(0, user_id=self.me)  # the demo's fast-forward, as the workspace
        self.assertEqual(self.report()["leases_expired"], 1)
        self.job(self.other, kind="verify_links", **dead)
        worker.drain(0)  # the worker's own upkeep
        self.assertEqual(self.report()["leases_expired"], 2)


class TestIdsInTheLog(OpsTest):
    def test_one_request_id_finds_the_click_and_what_it_set_off(self):
        _, deal = self.conversation(self.me)
        invoice = self.invoice(self.me, deal, status="sent")
        with logged() as lines, patch.dict(
            worker.KINDS, {"chase_invoice": worker.Kind(_refuse, 1, 30)}
        ):
            res = self.post(f"/invoices/{invoice}/chase")
            self.assertEqual(res.status_code, 202, res.text)
            self.drain()
        request_id = res.headers["x-request-id"]
        job = self.row("job", user_id=self.me)
        self.assertEqual(job["payload"]["request_id"], request_id)
        mine = [line for line in lines if line.get("request_id") == request_id]
        self.assertEqual(
            [line["logger"] for line in mine],
            ["clockwork.runs", "clockwork.http", "clockwork.worker"],
        )
        gave_up = mine[-1]
        self.assertEqual(
            (gave_up["level"], gave_up["job_id"], gave_up["run_id"]),
            ("error", str(job["id"]), res.json()["run_id"]),
        )
        self.assertIn("ValueError: no", gave_up["exception"])

    def test_a_job_draining_inside_another_request_keeps_its_own(self):
        self.job(self.me, kind="chase_invoice", payload={"request_id": "the-first"})
        with logged() as lines, patch.dict(
            worker.KINDS, {"chase_invoice": worker.Kind(lambda job: {}, 1, 30)}
        ):
            res = self.post("/clock/advance", json={"days": 1})
        self.assertEqual(res.status_code, 200, res.text)
        [done] = [line for line in lines if line["message"] == "job finished"]
        self.assertEqual(done["request_id"], "the-first")


def _refuse(job: dict) -> dict:
    raise ValueError("no")


class TestLeftNow(OpsTest):
    def row(self, metric: str, then: datetime) -> dict:
        return {"metric": metric, "capacity": 100.0, "remaining": 10.0,
                "refilled_at": then.isoformat()}

    def test_a_bucket_is_read_as_refilled_to_now(self):
        noon = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
        rolling, dated = Budget("a"), Budget("b", day_zone="UTC")
        hours = timedelta(hours=6)
        self.assertEqual(ops.left_now(self.row("requests_day", noon - hours), rolling, noon), 35.0)
        self.assertEqual(ops.left_now(self.row("requests_day", noon - hours), dated, noon), 10.0)
        yesterday = self.row("requests_day", noon - timedelta(hours=13))
        self.assertEqual(ops.left_now(yesterday, dated, noon), 100.0)
        self.assertEqual(
            ops.left_now(self.row("tokens_minute", noon - hours), rolling, noon), 100.0
        )
