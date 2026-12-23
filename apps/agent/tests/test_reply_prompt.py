"""What the agent is asked when a client answers."""

import unittest

from clockwork.runs import reply_prompt


class ReplyPromptTest(unittest.TestCase):
    def test_a_price_question_may_be_answered_with_a_quote(self):
        asked = reply_prompt("t-1", "d-1", how=" by email")
        self.assertIn("by email on thread t-1 (deal d-1)", asked)
        self.assertIn("draft a quote", asked)

    def test_with_no_deal_there_is_nothing_to_quote(self):
        asked = reply_prompt("t-1", None)
        self.assertNotIn("quote", asked)
        self.assertIn("draft a reply", asked)
