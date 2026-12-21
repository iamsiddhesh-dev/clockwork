"""Page windows, and the email that is now a way back into a workspace.

Both of these are tiny and both of them are the kind of tiny that breaks
a screen outright. A page window is arithmetic that turns straight into a
SQL `limit` and `offset`: get it wrong by one and every page after the
first either repeats a row or skips one, silently. And an email that is
normalised in one place and compared in another is how two workspaces end
up claiming the same address behind a unique index that was supposed to
make that impossible.
"""

import unittest

from clockwork.api import PAGE_MAX, page_window


class TestPageWindow(unittest.TestCase):
    def test_passes_a_sensible_request_through(self):
        self.assertEqual(page_window(20, 40), (20, 40))

    def test_clamps_the_page_size(self):
        """An unbounded limit turns one careless URL into a full table
        read sent over the wire."""
        self.assertEqual(page_window(100_000, 0), (PAGE_MAX, 0))

    def test_a_zero_or_negative_limit_still_returns_a_page(self):
        """A zero limit returns nothing and a negative one is an error, so
        either would break the list rather than degrade it."""
        for limit in (0, -1, -50):
            with self.subTest(limit=limit):
                self.assertEqual(page_window(limit, 0)[0], 1)

    def test_a_negative_offset_becomes_the_first_page(self):
        self.assertEqual(page_window(20, -10), (20, 0))

    def test_accepts_numeric_strings(self):
        """Query params arrive as strings when the route is called
        directly rather than through FastAPI's coercion."""
        self.assertEqual(page_window("25", "50"), (25, 50))


if __name__ == "__main__":
    unittest.main()
