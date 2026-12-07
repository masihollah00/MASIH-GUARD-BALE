import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import instance_lock


class InstanceLockTests(unittest.TestCase):
    def tearDown(self):
        instance_lock.release_instance_lock()

    def test_only_one_process_can_hold_same_data_directory_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = Path(folder) / "data.sqlite3"
            self.assertTrue(instance_lock.acquire_instance_lock(db_path))
            with self.assertRaises(RuntimeError):
                # Simulate another bot process by attempting a second OS lock.
                import fcntl
                handle = open(Path(folder) / ".masih_guard_instance.lock", "a+", encoding="utf-8")
                try:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    handle.close()

    def test_lock_is_released_cleanly(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = Path(folder) / "data.sqlite3"
            instance_lock.acquire_instance_lock(db_path)
            instance_lock.release_instance_lock()
            self.assertIsNone(instance_lock._LOCK_HANDLE)


if __name__ == "__main__":
    unittest.main()
