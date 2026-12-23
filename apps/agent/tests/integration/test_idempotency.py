"""The same write sent twice with one Idempotency-Key happens once."""

import threading
import time
import uuid
from unittest.mock import patch

from clockwork.idempotency import REPLAYED
from clockwork.repo import approvals
from tests.integration.base import DatabaseTest

BROKEN = RuntimeError("the database went away")


class KeyTest(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.key = uuid.uuid4().hex

    def reply(self, user: str | None = None) -> tuple[str, str]:
        thread, _ = self.conversation(user or self.me)
        card = self.approval(user or self.me, "send_email", thread_id=thread, body="Hello")
        return thread, f"/approvals/{card}/approve"

    def send(self, path: str, key: str | None = None, **kw):
        return self.post(path, headers={"Idempotency-Key": key or self.key}, **kw)

    def assert_sent_once(self, thread: str, path: str) -> None:
        self.end_hold(path.split("/")[2])
        self.assertEqual(len(self.rows("message", thread_id=thread)), 1)
        self.assertEqual(self.rows("job", user_id=self.me, kind="carry_out", status="queued"), [])

    def test_the_second_request_gets_the_first_answer(self):
        thread, path = self.reply()
        first, second = self.send(path), self.send(path)
        self.assertEqual((first.status_code, second.status_code), (202, 202))
        self.assertEqual(first.json(), second.json())
        self.assertNotIn(REPLAYED, first.headers)
        self.assertEqual(second.headers[REPLAYED], "true")
        self.assert_sent_once(thread, path)
        self.assertEqual(len(self.rows("agent_run", user_id=self.me)), 1)

    def test_without_a_key_nothing_is_remembered(self):
        _, path = self.reply()
        self.assertEqual([self.post(path).status_code for _ in range(2)], [202, 409])
        self.assertEqual(self.rows("idempotency_key", user_id=self.me), [])

    def test_many_at_once_all_get_the_one_answer(self):
        for _ in range(5):
            thread, path = self.reply()
            key = uuid.uuid4().hex
            answers = self.at_once(*[lambda p=path, k=key: self.send(p, k)] * 6)
            self.assertEqual([a.status_code for a in answers], [202] * 6)
            self.assertEqual(len({a.json()["run_id"] for a in answers}), 1)
            self.assertEqual(sum(REPLAYED in a.headers for a in answers), 5)
            self.assert_sent_once(thread, path)

    def test_a_duplicate_waits_for_the_one_in_flight(self):
        """The first is held open mid-transaction. The duplicate must neither
        run the work nor answer before the first has finished."""
        thread, path = self.reply()
        inside, release = threading.Event(), threading.Event()
        real = approvals.mark_held

        def slow(*a, **kw):
            inside.set()
            release.wait(10)
            return real(*a, **kw)

        answers = {}
        with patch("clockwork.repo.approvals.mark_held", slow):
            first = threading.Thread(target=lambda: answers.update(first=self.send(path)))
            first.start()
            self.assertTrue(inside.wait(10))
            second = threading.Thread(target=lambda: answers.update(second=self.send(path)))
            second.start()
            time.sleep(0.5)
            self.assertNotIn("second", answers)
            release.set()
            first.join(10)
            second.join(10)
        self.assertEqual(answers["first"].json(), answers["second"].json())
        self.assertIn(REPLAYED, answers["second"].headers)
        self.assert_sent_once(thread, path)

    def test_a_duplicate_takes_over_when_the_one_in_flight_fails(self):
        thread, path = self.reply()
        inside, release = threading.Event(), threading.Event()
        real, calls = approvals.mark_held, []

        def fails_once(*a, **kw):
            calls.append(1)
            if len(calls) == 1:
                inside.set()
                release.wait(10)
                raise BROKEN
            return real(*a, **kw)

        answers = {}
        with patch("clockwork.repo.approvals.mark_held", fails_once):
            first = threading.Thread(target=lambda: answers.update(first=self.send(path)))
            first.start()
            self.assertTrue(inside.wait(10))
            second = threading.Thread(target=lambda: answers.update(second=self.send(path)))
            second.start()
            time.sleep(0.3)
            release.set()
            first.join(10)
            second.join(10)
        self.assertEqual((answers["first"].status_code, answers["second"].status_code), (500, 202))
        self.assertNotIn(REPLAYED, answers["second"].headers)
        self.assert_sent_once(thread, path)

    def test_an_error_is_not_remembered(self):
        thread, path = self.reply()
        with patch("clockwork.repo.approvals.mark_held", side_effect=BROKEN):
            self.assertEqual(self.send(path).status_code, 500)
        self.assertEqual(self.rows("idempotency_key", user_id=self.me), [])
        again = self.send(path)
        self.assertEqual(again.status_code, 202, again.text)
        self.assert_sent_once(thread, path)

    def test_a_key_used_for_something_else_is_refused(self):
        _, path = self.reply()
        _, other = self.reply()
        self.assertEqual(self.send(path).status_code, 202)
        self.assertEqual(self.send(other).status_code, 422)
        edit = other.removesuffix("/approve")
        bodies = [{"payload": {"body": text}} for text in ("one", "two")]
        key = uuid.uuid4().hex
        codes = [
            self.call("PATCH", edit, json=body, headers={"Idempotency-Key": key}).status_code
            for body in bodies
        ]
        self.assertEqual(codes, [200, 422])

    def test_two_workspaces_may_use_the_same_key(self):
        _, mine = self.reply()
        _, theirs = self.reply(self.other)
        self.assertEqual(self.send(mine).status_code, 202)
        res = self.send(theirs, user=self.other)
        self.assertEqual(res.status_code, 202)
        self.assertNotIn(REPLAYED, res.headers)

    def test_a_key_is_forgotten_after_a_day(self):
        _, path = self.reply()
        self.send(path)
        self.db.execute(
            "update idempotency_key set created_at = now() - interval '25 hours' where user_id = %s",
            [self.me],
        )
        # done again for real, and refused because the card is decided
        self.assertEqual(self.send(path).status_code, 409)

    def test_an_empty_or_huge_key_is_refused(self):
        _, path = self.reply()
        for key in ("", "k" * 201):
            res = self.post(path, headers={"Idempotency-Key": key})
            self.assertEqual(res.status_code, 400, key)

    def test_every_route_that_takes_a_key_answers_twice_the_same(self):
        self.insert("profile", user_id=self.me, name="Sam", payment_terms="net 14")
        _, deal = self.conversation(self.me)
        accepted = self.quote(self.me, deal, status="accepted", line_items=[])
        sent = [self.quote(self.me, deal, status="sent") for _ in range(2)]
        invoices = [self.invoice(self.me, deal, status="sent", number=f"T-{i}") for i in range(2)]
        opportunity = self.insert("opportunity", user_id=self.me, external_id="x", title="T")
        job = self.insert("job", user_id=self.me, kind="chase_invoice", status="dead", attempts=1)
        _, approve = self.reply()
        _, reject = self.reply()
        for path in (
            approve,
            reject.replace("/approve", "/reject"),
            f"/quotes/{sent[0]}/accepted",
            f"/quotes/{sent[1]}/declined",
            f"/quotes/{accepted}/invoice",
            f"/invoices/{invoices[0]}/paid",
            f"/invoices/{invoices[1]}/chase",
            f"/opportunities/{opportunity}/dismiss",
            f"/jobs/{job}/retry",
        ):
            with self.subTest(path=path):
                key = uuid.uuid4().hex
                first, second = self.send(path, key), self.send(path, key)
                self.assertLess(first.status_code, 300, first.text)
                self.assertEqual(
                    (first.status_code, first.json()), (second.status_code, second.json())
                )
                self.assertIn(REPLAYED, second.headers)
