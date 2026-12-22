import threading
import unittest
from unittest import mock

from learningx import northflank_worker as w


class CountingStop(threading.Event):
    """wait() returns at once and the loop is stopped after `limit` waits."""

    def __init__(self, limit):
        super().__init__()
        self.limit = limit
        self.waits = 0

    def wait(self, timeout=None):
        self.waits += 1
        if self.waits >= self.limit:
            self.set()
        return self.is_set()


class IdleWorkerTests(unittest.TestCase):
    def run_loop(self, marker, cycles=40):
        stop = CountingStop(cycles)
        polls = []

        def fake_poll():
            polls.append(1)
            return {"result": "EMPTY"}

        with mock.patch.object(w, "validate_config"), \
                mock.patch.object(w, "poll_once", fake_poll), \
                mock.patch.object(w, "quiet_now", return_value=False), \
                mock.patch.object(w, "IDLE_AFTER_EMPTY_POLLS", 3), \
                mock.patch.object(w.threading, "Thread"), \
                mock.patch.object(w.wake, "read", side_effect=marker):
            w.run(stop, poll_interval=2)
        return len(polls)

    def test_idle_worker_with_a_still_marker_stops_querying_the_database(self):
        # 3 polls to become idle, one for the first marker look, then none for 36 cycles.
        self.assertLessEqual(self.run_loop(lambda kind: "same"), 5)

    def test_a_moving_marker_keeps_the_worker_polling(self):
        counter = iter(range(1000))
        self.assertGreaterEqual(self.run_loop(lambda kind: str(next(counter))), 35)

    def test_an_unreadable_marker_keeps_the_old_behaviour(self):
        self.assertGreaterEqual(self.run_loop(lambda kind: None), 35)


if __name__ == "__main__":
    unittest.main()
