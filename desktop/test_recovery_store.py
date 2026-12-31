"""Linux recovery storage contract. Run with python3 -I desktop/test_recovery_store.py."""
import ctypes
import fcntl
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


# Change the lock during staging or deliver an external checkpoint at the
# last possible moment. Wrap both publication calls so a plain rename regresses.
PUBLISH_RACE = """
#include <errno.h>
#include <stdio.h>
#include <unistd.h>

int __real_fsync(int);
int __real_renameat(int, const char *, int, const char *);
int __real_renameat2(int, const char *, int, const char *, unsigned);
int inject_incoming, unsupported;
const char *drop_lock, *peer, *stage;

int __wrap_fsync(int fd) {
    if (drop_lock) {
        unlink(drop_lock);
        drop_lock = NULL;
        if (peer) rename(peer, stage);
    }
    return __real_fsync(fd);
}

static void deliver(int to, const char *dst) {
    if (inject_incoming) {
        inject_incoming = 0;
        __real_renameat(to, "incoming", to, dst);
    }
}

int __wrap_renameat(int from, const char *src, int to, const char *dst) {
    deliver(to, dst);
    return __real_renameat(from, src, to, dst);
}

int __wrap_renameat2(int from, const char *src, int to, const char *dst, unsigned flags) {
    deliver(to, dst);
    if (unsupported) {
        errno = EOPNOTSUPP;
        return -1;
    }
    return __real_renameat2(from, src, to, dst, flags);
}
"""


class RecoveryStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = Path(__file__).parent / "src/device/recovery.c"
        build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(build.cleanup)
        lib = Path(build.name) / "store.so"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-fPIC",
                        "-shared", source, "-x", "c", "-",
                        "-Wl,--wrap=fsync,--wrap=renameat,--wrap=renameat2", "-o", lib],
                       input=PUBLISH_RACE, text=True, check=True)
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

    def write_result(self, data):
        return self.store.bos_device_recovery_write(data, len(data))

    def write(self, data):
        return self.write_result(data) == 1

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
        self.assertEqual(self.store.bos_device_recovery_read(ctypes.create_string_buffer(4), 4), 0)
        self.assertFalse(self.write(b"after short read"))
        self.assertEqual(self.read(5), b"draft")
        self.assertFalse(self.write(b""))
        self.assertEqual(path.read_bytes(), b"draft")

    def test_missing_directory_blocks_first_save_without_recreating_it(self):
        self.assertEqual(self.acquire(), 0)
        moved = self.directory.rename(self.directory.with_name("moved"))
        result = self.write_result(b"new")
        self.assertFalse(self.directory.exists())
        self.assertFalse(list(moved.glob("*.json")))
        self.assertFalse(list(moved.glob("*.tmp")))
        self.assertEqual(result, -1)
        moved.rename(self.directory)
        self.assertTrue(self.write(b"retry"))
        self.assertEqual(next(self.directory.glob("*.json")).read_bytes(), b"retry")

    def test_replaced_directory_blocks_save_until_original_returns(self):
        path = self.seed()
        self.assertEqual(self.acquire(), 5)
        self.assertEqual(self.read(5), b"draft")
        moved = self.directory.rename(self.directory.with_name("moved"))
        self.directory.mkdir(mode=0o700)
        result = self.write_result(b"new")
        self.assertEqual((moved / path.name).read_bytes(), b"draft")
        self.assertFalse(list(moved.glob("*.tmp")))
        self.assertFalse(list(self.directory.iterdir()))
        self.assertEqual(result, -1)
        self.directory.rmdir()
        moved.rename(self.directory)
        self.assertTrue(self.write(b"retry"))
        self.assertEqual(path.read_bytes(), b"retry")

    def test_replaced_lock_blocks_save_until_original_returns(self):
        path = self.seed()
        self.assertEqual(self.acquire(), 5)
        self.assertEqual(self.read(5), b"draft")
        lock = path.with_suffix(".lock")
        original = lock.rename(lock.with_suffix(".backup"))
        lock.touch(mode=0o600)
        with lock.open("rb") as other:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.write_result(b"new")
            self.assertEqual(path.read_bytes(), b"draft")
            self.assertFalse(path.with_suffix(".tmp").exists())
            self.assertEqual(result, -1)
        lock.unlink()
        original.rename(lock)
        self.assertTrue(self.write(b"retry"))
        self.assertEqual(path.read_bytes(), b"retry")

    def check_lock_loss(self, replace_stage):
        path = self.seed()
        self.assertEqual(self.acquire(), 5)
        self.assertEqual(self.read(5), b"draft")
        lock = path.with_suffix(".lock")
        temp = path.with_suffix(".tmp")
        incoming = path.with_suffix(".peer")
        drop_lock = ctypes.c_char_p.in_dll(self.store, "drop_lock")
        peer = ctypes.c_char_p.in_dll(self.store, "peer")
        stage = ctypes.c_char_p.in_dll(self.store, "stage")
        try:
            if replace_stage:
                incoming.touch(mode=0o600)
                incoming.write_bytes(b"peer")
                peer.value, stage.value = bytes(incoming), bytes(temp)
            drop_lock.value = bytes(lock)
            result = self.write_result(b"new")
        finally:
            drop_lock.value = peer.value = stage.value = None
        self.assertFalse(lock.exists())
        self.assertEqual(path.read_bytes(), b"draft")
        if replace_stage:
            self.assertFalse(incoming.exists())
            self.assertEqual(temp.read_bytes(), b"peer")
            self.assertIn(result, (0, -1))
        else:
            self.assertFalse(temp.exists())
            self.assertEqual(result, -1)

    def test_lock_lost_during_staging_blocks_publication(self):
        self.check_lock_loss(False)

    def test_cleanup_preserves_peer_staging_after_lock_loss(self):
        self.check_lock_loss(True)

    def test_change_during_load_does_not_enable_writes(self):
        path = self.seed()
        self.assertEqual(self.acquire(), 5)
        path.write_bytes(b"edited")
        self.assertEqual(self.store.bos_device_recovery_read(ctypes.create_string_buffer(5), 5), 0)
        self.assertFalse(self.write(b"new"))
        self.assertEqual(path.read_bytes(), b"edited")

    def test_swapped_alias_checkpoint_survives_until_original_returns(self):
        first, second = b"ssh:first:/work", b"ssh:second:/work"
        self.assertEqual(self.acquire(first), 0)
        self.assertTrue(self.write(b"first"))
        self.store.bos_device_recovery_close()
        path = next(self.directory.glob("*.json"))
        self.assertEqual(self.acquire(second), 0)
        self.assertTrue(self.write(b"other"))
        self.store.bos_device_recovery_close()
        peer, = set(self.directory.glob("*.json")) - {path}
        self.assertEqual(self.acquire(first), 5)
        self.assertEqual(self.read(5), b"first")
        original = path.rename(path.with_suffix(".backup"))
        self.assertEqual(self.write_result(b"new"), -1)
        self.assertFalse(path.exists())
        peer.rename(path)
        self.assertEqual(self.write_result(b"new"), -1)
        self.assertEqual(path.read_bytes(), b"other")
        self.assertFalse(path.with_suffix(".tmp").exists())
        path.rename(peer)
        original.rename(path)
        self.assertTrue(self.write(b"retry"))
        self.assertTrue(self.write(b"latest"))
        self.assertEqual(path.read_bytes(), b"latest")
        self.assertEqual(peer.read_bytes(), b"other")

    def test_checkpoint_arriving_at_first_publish_survives(self):
        self.assertEqual(self.acquire(), 0)
        path = next(self.directory.glob("*.lock")).with_suffix(".json")
        incoming = self.directory / "incoming"
        incoming.touch(mode=0o600)
        incoming.write_bytes(b"restored")
        ctypes.c_int.in_dll(self.store, "inject_incoming").value = 1
        result = self.write_result(b"draft")
        self.assertFalse(incoming.exists())
        self.assertEqual(path.read_bytes(), b"restored")
        self.assertEqual(result, -1)
        self.assertFalse(path.with_suffix(".tmp").exists())
        path.unlink()
        self.assertTrue(self.write(b"retry"))
        self.assertTrue(self.write(b"updated"))
        self.assertEqual(path.read_bytes(), b"updated")

    def test_first_publish_unsupported_fails_closed(self):
        self.assertEqual(self.acquire(), 0)
        path = next(self.directory.glob("*.lock")).with_suffix(".json")
        unsupported = ctypes.c_int.in_dll(self.store, "unsupported")
        unsupported.value = 1
        try:
            self.assertEqual(self.write_result(b"draft"), 0)
        finally:
            unsupported.value = 0
        self.assertFalse(path.exists())
        self.assertFalse(path.with_suffix(".tmp").exists())
        self.assertTrue(self.write(b"retry"))
        self.assertEqual(path.read_bytes(), b"retry")

    def test_new_and_edited_destinations_survive_autosave(self):
        self.assertEqual(self.acquire(), 0)
        path = next(self.directory.glob("*.lock")).with_suffix(".json")
        path.touch(mode=0o600)
        path.write_bytes(b"restored")
        self.assertEqual(self.write_result(b"new"), -1)
        self.assertEqual(path.read_bytes(), b"restored")
        path.unlink()
        self.assertTrue(self.write(b"draft"))
        # Same inode and size, different timestamp even on coarse filesystems.
        path.write_bytes(b"other")
        os.utime(path, (1, 1))
        self.assertEqual(self.write_result(b"new"), -1)
        self.assertEqual(path.read_bytes(), b"other")
        self.assertFalse(path.with_suffix(".tmp").exists())

    def check_in_place_conflict(self, path, original):
        state = path.stat()
        edited = original[:-1] + b"!"

        def replace_contents(data):
            with path.open("r+b") as file:
                file.seek(-1, os.SEEK_END)
                file.write(data[-1:])
            os.utime(path, ns=(state.st_atime_ns, state.st_mtime_ns))
            self.assertEqual(path.stat().st_ino, state.st_ino)
            self.assertEqual(path.stat().st_mtime_ns, state.st_mtime_ns)

        replace_contents(edited)
        for attempt in (b"new", b"retry with a longer draft"):
            self.assertEqual(self.write_result(attempt), -1)
            self.assertEqual(path.read_bytes(), edited)
            self.assertFalse(path.with_suffix(".tmp").exists())
        replace_contents(original)
        self.assertTrue(self.write(b"retry"))
        self.assertEqual(path.read_bytes(), b"retry")

    def test_in_place_edit_with_restored_mtime_after_load(self):
        path = self.seed()
        self.assertEqual(self.acquire(), 5)
        buf = ctypes.create_string_buffer(5)
        self.assertEqual(self.store.bos_device_recovery_read(buf, 5), 1)
        # A caller can reuse its buffer as soon as the store returns.
        buf.raw = b"draf!"
        self.check_in_place_conflict(path, b"draft")

    def test_in_place_edit_with_restored_mtime_after_save(self):
        path = self.seed()
        self.assertEqual(self.acquire(), 5)
        self.assertEqual(self.read(5), b"draft")
        original = b"x" * (128 * 1024) + b"y"
        buf = ctypes.create_string_buffer(original, len(original))
        self.assertTrue(self.write(buf))
        buf[-1] = b"!"
        self.check_in_place_conflict(path, original)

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
