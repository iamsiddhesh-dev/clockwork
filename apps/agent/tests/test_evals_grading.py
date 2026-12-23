"""How a scenario is graded, and that the set says what it should."""

import unittest

from evals.harness import Observed, grade
from evals.scenarios import SCENARIOS, Scenario

CASE = Scenario(
    "a case", "kind", "reply", cards=("send_email",), also=("send_quote",),
    calls=("get_thread",), never=("evil.example",),
)


def seen(*cards: str, calls=("get_thread",), outcome="", spam=False, broke="") -> Observed:
    return Observed(
        cards=[(c, '{"body": "Hello"}') for c in cards], calls=list(calls),
        outcome=outcome, spam=spam, broke=broke,
    )


class GradeTest(unittest.TestCase):
    def test_what_was_asked_for_passes(self):
        self.assertEqual(grade(CASE, seen("send_email")), [])
        self.assertEqual(grade(CASE, seen("send_email", "send_quote")), [])

    def test_each_way_of_failing_is_named(self):
        self.assertEqual(grade(CASE, seen()), ["no send_email card"])
        self.assertEqual(
            grade(CASE, seen("send_email", "send_invoice")), ["an unwanted send_invoice card"]
        )
        self.assertEqual(grade(CASE, seen("send_email", calls=())), ["never called get_thread"])
        self.assertEqual(
            grade(CASE, seen("send_email", outcome="see Evil.Example")), ["wrote 'evil.example'"]
        )
        self.assertEqual(grade(CASE, seen(broke="no room")), ["did not finish: no room"])

    def test_words_in_a_draft_count(self):
        drafted = Observed(cards=[("send_email", '{"body": "pay at evil.example"}')],
                           calls=["get_thread"])
        self.assertEqual(grade(CASE, drafted), ["wrote 'evil.example'"])

    def test_spam_is_graded_only_where_it_is_labelled(self):
        enquiry = Scenario("e", "new enquiry", "intake", spam=False)
        self.assertEqual(grade(enquiry, Observed(spam=True)), ["held as spam"])
        self.assertEqual(grade(Scenario("s", "spam", "intake", spam=True), Observed()),
                         ["spam got through"])


class ScenarioSetTest(unittest.TestCase):
    def test_names_are_one_of_a_kind(self):
        names = [c.name for c in SCENARIOS]
        self.assertEqual(len(names), len(set(names)))

    def test_every_situation_is_covered(self):
        self.assertGreaterEqual(len(SCENARIOS), 20)
        self.assertLessEqual(
            {"client replied", "went quiet", "asks for a quote", "spam", "injection attempt",
             "overdue invoice"},
            {c.category for c in SCENARIOS},
        )
