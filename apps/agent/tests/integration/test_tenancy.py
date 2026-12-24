"""One workspace cannot reach another through any route.

Workspace A gets one of everything. Workspace B then calls every route:
the ones that name one of A's rows must answer 404 (or 403) and change
nothing, and the lists must not mention A at all.

`ROUTES` classifies every route the api serves, and a test fails when a
route is added without being classified here, so a new route cannot skip
this suite by accident.
"""

import json
import re
import uuid

from fastapi.routing import APIRoute

from clockwork.api import app
from tests.integration.base import DatabaseTest

MARKER = "Tenancy Marker Zq"

# Routes that name a row of another workspace. The placeholder in the path
# says which of A's rows goes there; the body is whatever the route needs to
# get past validation.
FOREIGN = {
    ("GET", "/runs/{run_id}"): None,
    ("GET", "/runs/{run_id}/events"): None,
    ("GET", "/threads/{thread_id}"): None,
    ("PATCH", "/threads/{thread_id}"): {"contact_email": "b@example.com"},
    ("POST", "/threads/{thread_id}/messages"): {"body": "hello"},
    ("POST", "/threads/{thread_id}/not-spam"): None,
    ("POST", "/opportunities/{opportunity_id}/pitch"): None,
    ("POST", "/opportunities/{opportunity_id}/dismiss"): None,
    ("GET", "/opportunities/{opportunity_id}"): None,
    ("POST", "/opportunities/{opportunity_id}/restore"): None,
    ("GET", "/clients/{thread_id}"): None,
    ("GET", "/activity/{run_id}"): None,
    ("POST", "/deals/{deal_id}/quote"): None,
    ("POST", "/quotes/{quote_id}/accepted"): None,
    ("POST", "/quotes/{quote_id}/declined"): None,
    ("POST", "/quotes/{quote_id}/invoice"): None,
    ("POST", "/invoices/{invoice_id}/paid"): None,
    ("POST", "/invoices/{invoice_id}/paid/undo"): {"paid_at": "2026-01-01T00:00:00Z"},
    ("POST", "/invoices/{invoice_id}/chase"): None,
    ("GET", "/approvals/{approval_id}"): None,
    ("PATCH", "/approvals/{approval_id}"): {"payload": {"body": "changed"}},
    ("POST", "/approvals/{approval_id}/approve"): None,
    ("POST", "/approvals/{approval_id}/reject"): None,
    ("POST", "/approvals/{approval_id}/undo"): None,
    ("POST", "/jobs/{job_id}/retry"): None,
    ("DELETE", "/suppressions/{suppression_id}"): None,
}

# Reads of the caller's own workspace. B's answer must not mention A.
LISTS = {
    ("GET", "/accounts/me"),
    ("GET", "/runs"),
    ("GET", "/threads"),
    ("GET", "/profile"),
    ("GET", "/opportunities"),
    ("GET", "/opportunities/stats"),
    ("GET", "/sources"),
    ("GET", "/search"),
    ("GET", "/summary"),
    ("GET", "/today"),
    ("GET", "/overview"),
    ("GET", "/deals"),
    ("GET", "/quotes"),
    ("GET", "/invoices"),
    ("GET", "/clients"),
    ("GET", "/money"),
    ("GET", "/activity"),
    ("GET", "/approvals"),
    ("GET", "/clock"),
    ("GET", "/jobs"),
    ("GET", "/mailbox"),
    ("GET", "/suppressions"),
}

# Writes to the caller's own workspace that take no row id from the caller.
# Not called here: most of them reach a model or the network. Each passes
# the caller's user_id down, which tests/test_data_access.py checks.
OWN_WRITES = {
    ("POST", "/accounts"),
    ("POST", "/demo"),
    ("DELETE", "/accounts/me"),
    ("POST", "/profile/import"),
    ("PUT", "/profile"),
    # test_profile.py writes as B and reads A's back.
    ("PATCH", "/profile"),
    ("POST", "/opportunities/sync"),
    ("POST", "/opportunities/score"),
    ("POST", "/opportunities/verify"),
    ("POST", "/clock/advance"),
    ("POST", "/clock/reset"),
    ("POST", "/mailbox/connect"),
    ("POST", "/mailbox/callback"),
    ("DELETE", "/mailbox"),
    ("POST", "/mailbox/check"),
    # Says nothing about the thread it names; test_today.py has the other half.
    ("POST", "/threads/{thread_id}/read"),
    ("POST", "/suppressions"),
}

# No sign-in at all, by design.
PUBLIC = {
    ("GET", "/health"),
    ("GET", "/intake/{user_id}"),
    ("POST", "/intake/{user_id}"),
    ("POST", "/internal/worker/drain"),
    # Need a letter's id, which only its reader has (test_gmail.py).
    ("GET", "/stop/{user_id}/{letter_id}"),
    ("POST", "/stop/{user_id}/{letter_id}"),
}


# Counts across every workspace, for the deployment's owner and nobody else
# (test_ops.py).
OWNER_ONLY = {
    ("GET", "/ops"),
}


def served_routes() -> set[tuple[str, str]]:
    found = set()
    for route in app.routes:
        if isinstance(route, APIRoute):
            for method in route.methods - {"HEAD", "OPTIONS"}:
                found.add((method, route.path))
    return found


class RouteTableTest(DatabaseTest):
    def test_every_route_is_classified(self):
        classified = set(FOREIGN) | LISTS | OWN_WRITES | PUBLIC | OWNER_ONLY
        self.assertEqual(served_routes() - classified, set(), "classify new routes in ROUTES")
        self.assertEqual(classified - served_routes(), set(), "routes listed here are gone")


class CrossWorkspaceTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        a = self.me
        self.insert("profile", user_id=a, name=MARKER, email="a-marker@example.com")
        thread, deal = self.conversation(a)
        self.db.execute("update thread set contact_name = %s where id = %s", [MARKER, thread])
        self.insert("message", user_id=a, thread_id=thread, direction="inbound", body=MARKER)
        run = self.insert("agent_run", user_id=a, trigger_type="manual", status="completed")
        self.insert("agent_event", user_id=a, run_id=run, seq=1, kind="decision")
        opportunity = self.insert(
            "opportunity", user_id=a, external_id=MARKER, title=MARKER, status="scored"
        )
        quote = self.quote(a, deal, status="sent")
        invoice = self.invoice(a, deal, status="sent")
        approval = self.approval(a, "send_email", body=MARKER, thread_id=thread)
        job = self.insert("job", user_id=a, kind="scheduled_run", status="dead",
                          attempts=1, last_error=MARKER)
        self.db.execute(
            "insert into mailbox (user_id, email, refresh_token) values (%s, 'a-marker@example.com', 'x')",
            [a],
        )
        suppression = self.insert(
            "suppression", user_id=a, email="a-marker@example.com", reason="manual"
        )
        self.ids = {
            "suppression_id": suppression,
            "run_id": run,
            "thread_id": thread,
            "deal_id": deal,
            "opportunity_id": opportunity,
            "quote_id": quote,
            "invoice_id": invoice,
            "approval_id": approval,
            "job_id": job,
        }

    def path(self, template: str) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: self.ids[m.group(1)], template)

    def snapshot(self) -> dict:
        """Everything of A's that a write from B could change."""
        a = self.me
        return {
            table: self.db.execute(
                f"select * from {table} where user_id = %s order by id", [a]
            ).fetchall()
            for table in (
                "thread", "message", "deal", "opportunity", "quote", "invoice",
                "approval", "task", "agent_run", "job", "outbox", "suppression",
            )
        }

    def test_rows_named_from_another_workspace_are_not_found(self):
        before = self.snapshot()
        for (method, template), body in FOREIGN.items():
            with self.subTest(method=method, path=template):
                res = self.call(method, self.path(template), user=self.other, json=body)
                self.assertIn(res.status_code, (403, 404), res.text)
        self.assertEqual(self.snapshot(), before, "a refused call still changed A's rows")

    def test_lists_do_not_mention_another_workspace(self):
        secrets = [MARKER, "a-marker@example.com", self.me, *self.ids.values()]
        for method, path in sorted(LISTS):
            queries = [{"q": MARKER}] if path == "/search" else [{}]
            if path == "/approvals":
                queries = [{"status": "pending"}, {"status": "decided"}]
            for params in queries:
                with self.subTest(path=path, params=params):
                    res = self.call(method, path, user=self.other, params=params)
                    self.assertEqual(res.status_code, 200, res.text)
                    body = res.json()
                    if path == "/search":
                        body.pop("query")  # the search box, echoed back
                    text = json.dumps(body)
                    for secret in secrets:
                        self.assertNotIn(secret, text)

    def test_the_owner_can_reach_the_same_rows(self):
        """The refusals above are about B, not a broken fixture."""
        for template in ("/runs/{run_id}", "/threads/{thread_id}"):
            with self.subTest(path=template):
                res = self.call("GET", self.path(template))
                self.assertEqual(res.status_code, 200, res.text)


class SignInTest(DatabaseTest):
    def test_every_signed_in_route_needs_a_token(self):
        for method, template in sorted((set(FOREIGN) | LISTS | OWN_WRITES)):
            path = re.sub(r"\{\w+\}", self.me, template)
            with self.subTest(method=method, path=template):
                res = self.http.request(method, path)
                self.assertEqual(res.status_code, 401, res.text)

    def test_a_token_whose_workspace_is_gone_opens_nothing(self):
        """Deleted, or never made: the sign-in is real but names no account."""
        nobody = str(uuid.uuid4())
        for method, path in sorted(LISTS):
            with self.subTest(path=path):
                self.assertEqual(self.call(method, path, user=nobody).status_code, 401)
        self.assertEqual(self.rows("account", id=nobody), [])
