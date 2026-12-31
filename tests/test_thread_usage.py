"""Deterministic thread accounting checks using a temporary /proc task tree."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import thread_usage


class ThreadUsage(unittest.TestCase):
    def setUp(self):
        lab = tempfile.TemporaryDirectory()
        self.addCleanup(lab.cleanup)
        self.tasks = Path(lab.name)

    def task(self, tid, start=1, ticks=0, runtime=None, slices=1):
        path = self.tasks / str(tid)
        path.mkdir(exist_ok=True)
        fields = ["S"] + ["0"] * 19
        fields[11], fields[12], fields[19] = str(ticks), "1", str(start)
        (path / "stat").write_text(f"{tid} (same ) name) {' '.join(fields)}\n")
        if runtime is not None:
            (path / "schedstat").write_text(f"{runtime} 0 {slices}\n")

    def report(self, before):
        output = io.StringIO()
        with redirect_stdout(output):
            thread_usage.report(10, before, thread_usage.snapshot(self.tasks), 10)
        return output.getvalue()

    def test_separate_same_name_threads_and_limit_workers(self):
        for tid in range(10, 16):
            self.task(tid, runtime=100)
        before = thread_usage.snapshot(self.tasks)
        for tid in range(10, 16):
            self.task(tid, runtime=100 + (tid - 10) * 1_000_000, slices=31)
        text = self.report(before)
        self.assertIn("6 matched", text)
        self.assertIn("main 10 'same ) name': 0.000%", text)
        self.assertIn("worker 15 'same ) name': 0.050% of one core, 30 timeslices", text)
        self.assertNotIn("worker 11 ", text)

    def test_reused_and_vanished_tasks(self):
        self.task(10)
        self.task(11)
        before = thread_usage.snapshot(self.tasks)
        self.task(10, start=2)
        (self.tasks / "11/stat").unlink()
        self.assertIn("0 matched, 2 start-only, 1 end-only, 1 unreadable", self.report(before))

    def test_missing_scheduler_data_uses_ticks_at_both_ends(self):
        self.task(10)
        before = thread_usage.snapshot(self.tasks)
        self.task(10, ticks=os.sysconf("SC_CLK_TCK"), runtime=2_000_000)
        self.assertIn("10.000% of one core, stat ticks, schedstat unavailable", self.report(before))
        self.assertIn("thread counters unavailable", self.report(None))


if __name__ == "__main__":
    unittest.main()
