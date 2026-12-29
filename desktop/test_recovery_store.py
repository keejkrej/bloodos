"""Linux recovery storage contract. Run with python3 -I desktop/test_recovery_store.py."""
import ctypes
import fcntl
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class RecoveryStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = Path(__file__).parent / "src/device/recovery.c"
        build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(build.cleanup)
        lib = Path(build.name) / "store.so"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-fPIC",
                        "-shared", source, "-o", lib], check=True)
        cls.store = ctypes.CDLL(str(lib))
        pair = [ctypes.c_char_p, ctypes.c_size_t]
        cls.store.bos_device_recovery_open.argtypes = pair * 2
        cls.store.bos_device_recovery_read.argtypes = pair
        cls.store.bos_device_recovery_write.argtypes = pair
        cls.store.bos_device_recovery_close.restype = None

    def setUp(self):
        lab = tempfile.TemporaryDirectory(prefix="recovery store ")
        self.addCleanup(lab.cleanup)
        self.addCleanup(self.store.bos_device_recovery_close)
        self.directory = Path(lab.name) / "state/bloodos/device"

    def acquire(self, scope=b"local:/work"):
        path = bytes(self.directory)
        return self.store.bos_device_recovery_open(path, len(path), scope, len(scope))

    def write(self, data):
        return bool(self.store.bos_device_recovery_write(data, len(data)))

    def read(self, size):
        buffer = ctypes.create_string_buffer(size)
        self.assertEqual(self.store.bos_device_recovery_read(buffer, size), 1)
        return buffer.raw

    def seed(self):
        self.assertEqual(self.acquire(), 0)
        self.assertTrue(self.write(b"draft"))
        self.store.bos_device_recovery_close()
        return next(self.directory.glob("*.json"))

    def test_atomic_private_replacement_and_scope_isolation(self):
        old = os.umask(0)
        try:
            path = self.seed()
            self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.with_suffix(".lock").stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.acquire(b"ssh:box:/work"), 0)
            self.assertTrue(self.write(b"remote"))
            self.store.bos_device_recovery_close()
            path.with_suffix(".tmp").write_bytes(b"unfinished transaction")
            self.assertEqual(self.acquire(), 5)
            self.assertEqual(self.read(5), b"draft")
            with path.open("rb") as reader:
                self.assertTrue(self.write(b"replaced"))
                self.assertEqual(reader.read(), b"draft")
            self.assertEqual(path.read_bytes(), b"replaced")
            self.assertFalse(path.with_suffix(".tmp").exists())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        finally:
            os.umask(old)

    def test_locked_or_unread_state_cannot_be_replaced(self):
        path = self.seed()
        with path.with_suffix(".lock").open("rb") as other:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.acquire(), -2)
            self.assertFalse(self.write(b"wrong writer"))
        self.assertEqual(self.acquire(), 5)
        self.assertFalse(self.write(b"before read"))
        self.assertEqual(self.read(5), b"draft")
        self.assertFalse(self.write(b""))
        self.assertEqual(path.read_bytes(), b"draft")

    def test_reject_unsafe_paths_and_non_regular_files(self):
        path = self.seed()
        self.directory.chmod(0o755)
        self.assertEqual(self.acquire(), -1)
        self.directory.chmod(0o700)
        path.chmod(0o644)
        self.assertEqual(self.acquire(), -3)
        path.chmod(0o600)
        other = self.directory / "another"
        other.hardlink_to(path)
        self.assertEqual(self.acquire(), -3)
        path.unlink()
        path.symlink_to(other)
        self.assertEqual(self.acquire(), -3)
        self.assertFalse(self.write(b"overwritten"))
        self.assertEqual(other.read_bytes(), b"draft")
        path.unlink()
        os.mkfifo(path, 0o600)
        self.assertEqual(self.acquire(), -3)
        path.unlink()
        path.touch(mode=0o600)
        self.assertEqual(self.acquire(), -3)
        with path.open("wb") as file:
            file.truncate(16 * 1024 * 1024 + 1)
        self.assertEqual(self.acquire(), -3)
        original = self.directory.with_name("original")
        self.directory.rename(original)
        self.directory.symlink_to(original)
        self.assertEqual(self.acquire(), -1)


if __name__ == "__main__":
    unittest.main()
