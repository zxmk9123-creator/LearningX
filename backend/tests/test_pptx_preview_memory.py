import tempfile
import unittest
from pathlib import Path
from unittest import mock

from learningx import pptx_preview as pv

MB = 1024 * 1024


def cgroup_v2(tmp, limit, anon, cache=0):
    root = Path(tmp)
    (root / "memory.max").write_text(str(limit))
    (root / "memory.stat").write_text(
        f"anon {anon}\nfile {cache}\nkernel_stack 0\nslab_unreclaimable {MB}\nsock 0\nshmem 0\n")
    return root


class FreeMemoryTests(unittest.TestCase):
    def free(self, root):
        with mock.patch.object(pv, "CGROUP_ROOT", str(root)):
            return pv.free_memory_mb()

    def test_cache_is_not_counted_as_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = cgroup_v2(tmp, 256 * MB, 60 * MB, cache=150 * MB)
            self.assertAlmostEqual(self.free(root), 195, delta=1)  # 256 - 60 anon - 1 slab

    def test_unlimited_or_missing_cgroup_gives_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "memory.max").write_text("max")
            self.assertIsNone(self.free(tmp))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(self.free(tmp))

    def test_cgroup_v1(self):
        with tempfile.TemporaryDirectory() as tmp:
            sub = Path(tmp) / "memory"
            sub.mkdir()
            (sub / "memory.limit_in_bytes").write_text(str(512 * MB))
            (sub / "memory.stat").write_text(f"cache {300 * MB}\nrss {1}\ntotal_rss {100 * MB}\n")
            self.assertAlmostEqual(self.free(tmp), 412, delta=1)
        with tempfile.TemporaryDirectory() as tmp:
            sub = Path(tmp) / "memory"
            sub.mkdir()
            (sub / "memory.limit_in_bytes").write_text(str(1 << 62))
            self.assertIsNone(self.free(tmp))


class GuardTests(unittest.TestCase):
    def run_preview(self, free, **env):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(pv, "free_memory_mb", return_value=free), \
                mock.patch.object(pv.subprocess, "run") as run, \
                mock.patch.dict(pv.os.environ, env):
            ok = pv.generate_preview(Path(tmp) / "source.pptx", Path(tmp), 3)
        return ok, run

    def test_low_memory_skips_the_converter_instead_of_risking_the_worker(self):
        ok, run = self.run_preview(120)
        self.assertFalse(ok)
        run.assert_not_called()

    def test_enough_memory_runs_the_converter(self):
        ok, run = self.run_preview(400)
        run.assert_called_once()
        self.assertFalse(ok)  # no PDF came out of the mock; the point is that it ran

    def test_unknown_memory_does_not_block_the_converter(self):
        _, run = self.run_preview(None)
        run.assert_called_once()

    def test_threshold_and_timeout_come_from_the_environment(self):
        ok, run = self.run_preview(120, NIT_PPTX_PREVIEW_MIN_FREE_MB="100", NIT_PPTX_PREVIEW_TIMEOUT_SECONDS="300")
        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs["timeout"], 300)
        _, run = self.run_preview(400)
        self.assertEqual(run.call_args.kwargs["timeout"], pv.DEFAULT_TIMEOUT_SECONDS)

    def test_junk_values_fall_back_to_defaults(self):
        _, run = self.run_preview(400, NIT_PPTX_PREVIEW_TIMEOUT_SECONDS="soon", NIT_PPTX_PREVIEW_MIN_FREE_MB="lots")
        self.assertEqual(run.call_args.kwargs["timeout"], pv.DEFAULT_TIMEOUT_SECONDS)


if __name__ == "__main__":
    unittest.main()
