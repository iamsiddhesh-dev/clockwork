"""How many jobs the long-running worker runs at once."""

import unittest
from unittest.mock import patch

from clockwork import worker
from clockwork.repo import jobs


class LanesTest(unittest.TestCase):
    def lanes(self, asked: int) -> list[tuple[str, int | None]]:
        started = []
        with patch.object(worker.settings, "worker_lanes", asked), \
                patch.object(worker, "_lane", lambda name, stop, most: started.append((name, most))), \
                patch.object(worker.logs, "setup"), patch.object(worker.reporting, "setup"), \
                patch.object(worker.signal, "signal"), patch.object(worker, "close_pool"):
            worker.main()
        return started

    def test_as_many_lanes_as_asked_and_one_kept_for_someone_waiting(self):
        for asked in (2, 8):
            with self.subTest(asked):
                started = self.lanes(asked)
                self.assertEqual(len(started), asked)
                self.assertEqual(len({name for name, _ in started}), asked)
                limits = [most for _, most in started]
                self.assertEqual(limits.count(jobs.SOMEONE_IS_WAITING), 1)
                self.assertEqual(limits.count(None), asked - 1)

    def test_never_fewer_than_two(self):
        # One lane for anything and one for urgent work, or a click could wait
        # behind a long run.
        self.assertEqual(len(self.lanes(1)), 2)
