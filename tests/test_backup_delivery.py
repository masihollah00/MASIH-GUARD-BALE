import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database
import main


class FakeBot:
    def __init__(self):
        self.documents = []
        self.fail_once = True

    def send_document(self, *args, **kwargs):
        self.documents.append((args, kwargs))
        if self.fail_once:
            self.fail_once = False
            raise RuntimeError("temporary delivery failure")
        return True


class BackupDeliveryTests(unittest.TestCase):
    def test_failed_delivery_is_retried_after_throttle_and_success_is_not_resent(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            db_path = root / "bot.sqlite3"
            backup = root / "masih_guard_20261208.sqlite3"
            backup.write_bytes(b"verified-by-maintenance-test")
            with patch.object(database, "DB_PATH", db_path):
                database.init_db()
                bot = FakeBot()
                with patch.object(main, "OWNER_ID", 9001), \
                     patch.object(main, "get_latest_backup_path", return_value=backup), \
                     patch.object(main, "record_incident"), \
                     patch.object(main, "LAST_BACKUP_DELIVERY_DAY", ""), \
                     patch.object(main.time, "time", side_effect=[1000.0, 2001.0, 2002.0]):
                    self.assertFalse(main.deliver_backup_to_owner(bot))
                    self.assertFalse(main.deliver_backup_to_owner(bot)) is False
                    self.assertTrue(main.deliver_backup_to_owner(bot))
                    self.assertEqual(len(bot.documents), 2)
                    self.assertFalse(main.deliver_backup_to_owner(bot))
                    self.assertEqual(len(bot.documents), 2)


if __name__ == "__main__":
    unittest.main()
