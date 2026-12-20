"""Ruling postings out without a model call, which must never drop a good one
on a guess."""

import unittest

from clockwork.prefilter import overlap, profile_terms, select, under_budget_floor

PROFILE = {
    "skills": ["Python", "PostgreSQL", "Node.js"],
    "portfolio": [{"title": "Checkout", "tags": ["Stripe"]}],
    "min_project_budget": 1000,
    "rates": {"currency": "USD"},
}


def posting(body: str, **extra) -> dict:
    return {"title": "Contract work", "body": body, **extra}


class TestOverlap(unittest.TestCase):
    def test_counts_skills_and_project_tags(self):
        terms = profile_terms(PROFILE)
        self.assertEqual(overlap(posting("Python and Stripe."), terms), 2)

    def test_knows_other_spellings(self):
        terms = profile_terms(PROFILE)
        self.assertEqual(overlap(posting("Postgres behind a NodeJS service"), terms), 2)
        self.assertEqual(overlap(posting("We run Node.js."), terms), 1)

    def test_a_word_inside_another_word_does_not_count(self):
        self.assertEqual(overlap(posting("Javanese translator"), ["java"]), 0)
        self.assertEqual(overlap(posting("C++ and C# work"), ["c"]), 0)


class TestBudgetFloor(unittest.TestCase):
    def under(self, body: str) -> bool:
        return under_budget_floor(posting(body), PROFILE)

    def test_a_stated_budget_below_the_floor(self):
        self.assertTrue(self.under("Budget: $500"))
        self.assertTrue(self.under("This is a fixed-price $300 job"))
        self.assertTrue(self.under("budget of $200 - $800"))

    def test_a_budget_that_reaches_the_floor_stays(self):
        self.assertFalse(self.under("Budget: $2,000"))
        self.assertFalse(self.under("budget $500 to $3k"))
        self.assertFalse(self.under("Budget: $2k"))

    def test_rates_and_other_figures_are_not_budgets(self):
        self.assertFalse(self.under("Budget: $60/hr"))
        self.assertFalse(self.under("budget of $500 per month"))
        self.assertFalse(self.under("We raised $500 and sell a $20 app"))

    def test_another_currency_is_not_compared(self):
        self.assertFalse(self.under("Budget: €500"))

    def test_no_floor_means_no_filtering(self):
        self.assertFalse(under_budget_floor(posting("Budget: $5"), {"skills": []}))


class TestSelect(unittest.TestCase):
    def test_rules_out_then_ranks_by_overlap(self):
        rows = [
            posting("Python", id="one"),
            posting("Python, Stripe and Postgres", id="three"),
            posting("Python", id="dead", link_status="gone"),
            posting("Python. Budget: $100", id="cheap"),
            posting("Logo design", id="unrelated"),
        ]
        chosen, skipped = select(rows, PROFILE, limit=5)
        self.assertEqual([p["id"] for p in chosen], ["three", "one"])
        self.assertEqual(skipped, {"dead_link": 1, "under_budget": 1, "no_overlap": 1})

    def test_takes_only_the_top_few_and_keeps_newest_first_on_ties(self):
        rows = [posting("Python", id=str(i)) for i in range(4)]
        chosen, _ = select(rows, PROFILE, limit=2)
        self.assertEqual([p["id"] for p in chosen], ["0", "1"])

    def test_nothing_matching_falls_back_to_the_newest(self):
        rows = [posting("Logo design", id="a"), posting("Copywriting", id="b")]
        chosen, skipped = select(rows, PROFILE, limit=1)
        self.assertEqual([p["id"] for p in chosen], ["a"])
        self.assertEqual(skipped["no_overlap"], 0)


if __name__ == "__main__":
    unittest.main()
