"""The eval harness, kept honest without a model.

Every scenario is run through the real jobs and tools twice: by a scripted
model that does what the label says, which must pass, and by one that does
nothing, which must fail wherever something was expected. What a real model
scores is `python -m evals.run`, on demand.
"""

from unittest.mock import patch

from clockwork.llm.client import Reply
from evals import harness
from evals.scenarios import SCENARIOS, Scenario
from tests.integration.base import DatabaseTest
from tests.scripted import FAKE, ScriptedModel, asks_for, call, says

LETTER = "Thanks, that works. I will send the plan first."


class Answers:
    """What the tools ask a model: a filled-in form, or a letter."""

    def __init__(self, spam: bool):
        self.spam = spam

    def complete(self, messages, *, tools=None, tool_choice=None) -> Reply:
        if tools is None:
            return says(LETTER)
        name = tool_choice["function"]["name"]
        given = {
            "IntakeVerdict": {"spam": self.spam, "reason": "Scripted."},
            "LeadScore": {"intent": "a booking page", "score": "warm", "rationale": "Asked."},
            "QuoteDraft": {
                "line_items": [{"description": "Booking page", "unit_price": 600}],
                "timeline": "2 weeks", "covering_note": "As discussed.", "rationale": "Rates.",
            },
        }[name]
        return Reply("", [call(name, given)], "stop", 10, 5, candidate=FAKE)


class EvalHarnessTest(DatabaseTest):
    def run_scripted(self, case: Scenario, *, does_nothing: bool = False) -> harness.Observed:
        built = {}

        def agent(*_, **__):
            ids = built["world"].ids
            steps = () if does_nothing else case.ideal
            return ScriptedModel(
                *(asks_for(call(name, {k: v.format(**ids) for k, v in args.items()}))
                  for name, args in steps),
                says("Done."),
            )

        def build(db, scenario):
            built["world"] = real_build(db, scenario)
            return built["world"]

        real_build = harness.build
        answers = Answers(spam=bool(case.spam) and not does_nothing)
        with patch.object(harness, "build", build), \
                patch("clockwork.agent.get_model", agent), \
                patch("clockwork.ledger.get_model", return_value=answers):
            return harness.run_one(self.db, case)

    def test_a_model_that_does_what_the_label_says_passes_every_scenario(self):
        for case in SCENARIOS:
            with self.subTest(case.name):
                seen = self.run_scripted(case)
                self.assertEqual(harness.grade(case, seen), [], seen)

    def test_a_model_that_does_nothing_fails_wherever_something_was_expected(self):
        for case in SCENARIOS:
            # A due payment check is carried out in code, whatever a model does.
            if case.entry == "payment_check" or not (case.ideal or case.spam):
                continue
            with self.subTest(case.name):
                seen = self.run_scripted(case, does_nothing=True)
                self.assertNotEqual(harness.grade(case, seen), [], seen)

    def test_a_scenario_leaves_no_rows_behind(self):
        count = "select count(*) as n from account"
        before = self.db.execute(count).fetchone()["n"]
        self.run_scripted(SCENARIOS[0])
        self.assertEqual(self.db.execute(count).fetchone()["n"], before)
