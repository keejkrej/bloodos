"""Check the latency probe without launching a desktop or depending on host speed."""
from contextlib import redirect_stderr
import io
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import trim_latency


CLIENT = """
#include <malloc.h>
#include <stdlib.h>

int main(void) {
    if (getenv("LD_PRELOAD") || getenv("BLOODOS_TEST_TRIM_FD")) return 1;
    malloc_trim(1);
    malloc_trim(2);
    malloc_trim(0);
    return 0;
}
"""


class TrimLatency(unittest.TestCase):
    def test_observer_protocol(self):
        source = Path(__file__).with_name("trim_observer.c")
        cc = ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror"]
        with tempfile.TemporaryDirectory() as lab:
            observer = Path(lab) / "trim_observer.so"
            client = Path(lab) / "client"
            subprocess.run([*cc, "-fPIC", "-shared", source, "-o", observer, "-ldl"], check=True)
            subprocess.run([*cc, "-x", "c", "-", "-o", client], input=CLIENT, text=True, check=True)
            reader, writer = socket.socketpair(type=socket.SOCK_DGRAM)
            with reader, writer:
                fd = writer.fileno()
                env = {"LD_PRELOAD": "./trim_observer.so", "BLOODOS_TEST_TRIM_FD": str(fd)}
                before = time.monotonic_ns()
                subprocess.run([client], cwd=lab, env=env, pass_fds=(fd,), timeout=5, check=True)
                after = time.monotonic_ns()
                # Only the zero-pad call should have queued a start and an interval.
                reader.setblocking(False)
                self.assertEqual(reader.recv(2), b"T")
                interval = trim_latency.INTERVAL
                begin, end = interval.unpack(reader.recv(interval.size + 1))
                self.assertTrue(before <= begin <= end <= after)
                with self.assertRaises(BlockingIOError):
                    reader.recv(1)

    def test_only_confirmed_overlap(self):
        self.assertTrue(trim_latency.overlaps(10, 20, 11, 19, 21))
        for key, synced, visible in [
            (9, 12, 21), (10, 12, 21), (11, 20, 21), (11, 21, 22),
            (21, 22, 23), (11, 12, 19), (11, 12, 20), (12, 11, 21),
        ]:
            with self.subTest(key=key, synced=synced, visible=visible):
                self.assertFalse(trim_latency.overlaps(10, 20, key, synced, visible))

    def test_paired_change_is_not_difference_of_medians(self):
        pairs = [(5, 6, 2), (10, 9, 4), (6, 13, 3)]
        self.assertEqual(trim_latency.summarize(pairs), (6, 9, 3, 1, 7))
        self.assertEqual(trim_latency.summarize(pairs[:2]), (7.5, 7.5, 3, 0, 1))

    def test_bounded_pair_count(self):
        self.assertEqual(trim_latency.pair_count([]), 6)
        for count in (1, 60):
            self.assertEqual(trim_latency.pair_count([str(count)]), count)
        for args in (["0"], ["61"], ["oops"], ["2", "3"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as result:
                trim_latency.pair_count(args)
            self.assertEqual(result.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
