"""The server's start lines: the drafting the model runs, and an idle sleep said once."""
import unittest

from serve.config import shared_line, start_items, with_spec


class StartLines(unittest.TestCase):
    def test_spec_is_the_engine_s_window(self):
        self.assertEqual(with_spec(["ctx=1048576", "pool=12"], 3), ["ctx=1048576", "pool=12", "verify-window=3"])
        # lookup widens --spec 7 to 8; the flag as given leaves the line but is said beside the window
        self.assertEqual(with_spec(["spec=7", "pool=8"], 8), ["pool=8", "verify-window=8", "requested-spec=7"])
        self.assertEqual(with_spec(["spec=7", "pool=8"], 0), ["pool=8", "verify-window=0", "requested-spec=7"])
        self.assertEqual(with_spec(["spec=7", "pool=8"], 7), ["pool=8", "verify-window=7"])      # equal: said once
        self.assertEqual(with_spec(["pool=8"], None), ["pool=8"])                     # an engine with no answer
        self.assertEqual(with_spec(["spec=7", "pool=8"], None), ["spec=7", "pool=8"])

    def test_requested_spec_is_the_winning_flag(self):
        self.assertEqual(with_spec(start_items(["--spec", "5"], ["--spec", "7"]), 8),
                         ["verify-window=8", "requested-spec=7"])
        self.assertEqual(with_spec(start_items(["--spec", "5"], ["--spec", "8"]), 8), ["verify-window=8"])
        self.assertEqual(with_spec(start_items(["--spec", "7"], []), 8), ["verify-window=8", "requested-spec=7"])

    def test_a_shared_sleep_is_said_once(self):
        self.assertEqual(shared_line(["reserve=500MiB"], [300, 300]), ("reserve=500MiB sleep=300s", True))
        self.assertEqual(shared_line(["reserve=500MiB"], [300, 60]), ("reserve=500MiB", False))
        self.assertEqual(shared_line([], [None, None]), ("", False))
        self.assertEqual(shared_line([], [300]), ("", False))                        # one model says it itself


if __name__ == "__main__":
    unittest.main()
