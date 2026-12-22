import os
import unittest
from unittest import mock

from botocore.exceptions import ClientError

from learningx import wake


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def gate_with(values, safety=1800, clock=None):
    """A gate whose marker reads come from `values` (the last one repeats)."""
    items = list(values)

    def reader(kind):
        return items.pop(0) if len(items) > 1 else items[0]

    return wake.IdleGate("ingest", safety_seconds=safety, clock=clock or FakeClock(), reader=reader)


class IdleGateTests(unittest.TestCase):
    def test_busy_worker_always_polls(self):
        gate = gate_with(["a"])
        self.assertTrue(gate.should_poll(False))
        self.assertTrue(gate.should_poll(False))

    def test_idle_worker_skips_the_database_while_the_marker_is_unchanged(self):
        gate = gate_with(["a"])
        self.assertTrue(gate.should_poll(True))   # first look at the marker
        self.assertFalse(gate.should_poll(True))
        self.assertFalse(gate.should_poll(True))

    def test_a_changed_marker_wakes_the_worker(self):
        gate = gate_with(["a", "a", "b", "b"])
        self.assertTrue(gate.should_poll(True))
        self.assertFalse(gate.should_poll(True))
        self.assertTrue(gate.should_poll(True))   # marker moved on
        self.assertFalse(gate.should_poll(True))

    def test_an_unreadable_marker_falls_back_to_polling(self):
        gate = gate_with([None])
        for _ in range(3):
            self.assertTrue(gate.should_poll(True))

    def test_a_missing_marker_is_not_a_change(self):
        gate = gate_with([""])
        self.assertTrue(gate.should_poll(True))
        self.assertFalse(gate.should_poll(True))

    def test_safety_poll_runs_even_without_a_marker_change(self):
        clock = FakeClock()
        gate = gate_with(["a"], safety=600, clock=clock)
        self.assertTrue(gate.should_poll(True))
        gate.polled()
        clock.now = 599
        self.assertFalse(gate.should_poll(True))
        clock.now = 600
        self.assertTrue(gate.should_poll(True))
        gate.polled()
        self.assertFalse(gate.should_poll(True))

    def test_zero_turns_the_gate_off(self):
        gate = gate_with(["a"], safety=0)
        self.assertTrue(gate.should_poll(True))
        self.assertTrue(gate.should_poll(True))

    def test_env_sets_the_safety_interval_and_junk_uses_the_default(self):
        with mock.patch.dict(os.environ, {"NIT_WORKER_SAFETY_POLL_SECONDS": "120"}):
            self.assertEqual(wake.IdleGate("ingest").safety, 120)
        with mock.patch.dict(os.environ, {"NIT_WORKER_SAFETY_POLL_SECONDS": "soon"}):
            self.assertEqual(wake.IdleGate("ingest").safety, wake.SAFETY_POLL_SECONDS)


class MarkerTests(unittest.TestCase):
    def client(self):
        return mock.Mock()

    def test_signal_writes_only_a_timestamp(self):
        client = self.client()
        env = {"NIT_STORAGE_BUCKET": "bucket"}
        with mock.patch.object(wake, "_s3", return_value=client), \
                mock.patch.object(wake.private_store, "available", return_value=True), \
                mock.patch.dict(os.environ, env):
            self.assertTrue(wake.signal("suitability"))
        kwargs = client.put_object.call_args.kwargs
        self.assertEqual(kwargs["Key"], "wake/suitability")
        self.assertRegex(kwargs["Body"].decode("ascii"), r"^[0-9.]+$")

    def test_signal_failure_never_raises(self):
        client = self.client()
        client.put_object.side_effect = RuntimeError("down")
        with mock.patch.object(wake, "_s3", return_value=client), \
                mock.patch.object(wake.private_store, "available", return_value=True), \
                mock.patch.dict(os.environ, {"NIT_STORAGE_BUCKET": "bucket"}):
            self.assertFalse(wake.signal("ingest"))

    def test_signal_without_storage_does_nothing(self):
        with mock.patch.object(wake.private_store, "available", return_value=False), \
                mock.patch.object(wake, "_s3") as s3:
            self.assertFalse(wake.signal("ingest"))
        s3.assert_not_called()

    def test_unknown_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            wake._key("coaching")

    def test_read_maps_missing_to_empty_and_errors_to_none(self):
        client = self.client()
        missing = ClientError({"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject")
        denied = ClientError({"Error": {"Code": "403"}, "ResponseMetadata": {"HTTPStatusCode": 403}}, "HeadObject")
        with mock.patch.object(wake, "_s3", return_value=client), \
                mock.patch.dict(os.environ, {"NIT_STORAGE_BUCKET": "bucket"}):
            client.head_object.side_effect = missing
            self.assertEqual(wake.read("ingest"), "")
            client.head_object.side_effect = denied
            self.assertIsNone(wake.read("ingest"))
            client.head_object.side_effect = TimeoutError()
            self.assertIsNone(wake.read("ingest"))
            client.head_object.side_effect = None
            client.head_object.return_value = {"ETag": '"x"', "LastModified": "t"}
            self.assertEqual(wake.read("ingest"), '"x"|t')


class EnqueuePointTests(unittest.TestCase):
    def test_upload_completion_sends_the_ingest_marker(self):
        import asyncio
        from learningx import ingest_queue
        with mock.patch.dict(os.environ, {"NIT_WORKER_BACKEND": "northflank_poll"}), \
                mock.patch.object(ingest_queue.wake, "signal") as signal:
            asyncio.run(ingest_queue._dispatch_job("job", 0))
        signal.assert_called_once_with("ingest")

    def test_queued_check_sends_the_suitability_marker_only_for_the_polling_worker(self):
        from fastapi import BackgroundTasks
        from learningx import classroom
        tasks = BackgroundTasks()
        with mock.patch.dict(os.environ, {"NIT_WORKER_BACKEND": "northflank_poll"}):
            classroom._dispatch_check(tasks, "row", "rev")
        self.assertEqual([(t.func, t.args) for t in tasks.tasks], [(wake.signal, ("suitability",))])
        tasks = BackgroundTasks()
        with mock.patch.dict(os.environ, {"NIT_WORKER_BACKEND": ""}):
            classroom._dispatch_check(tasks, "row", "rev")
        self.assertEqual([t.func for t in tasks.tasks], [classroom.fit.process])


if __name__ == "__main__":
    unittest.main()
