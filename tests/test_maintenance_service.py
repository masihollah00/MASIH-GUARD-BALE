import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

import database
import maintenance_service


class DatabaseMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "data" / "bot.sqlite3"
        self.db_path.parent.mkdir(parents=True)
        self.db_patch = patch("database.DB_PATH", self.db_path)
        self.db_patch.start()
        self.env_patch = patch.dict(os.environ, {"DATABASE_BACKUP_DIR": str(self.root / "private-backups"),
                                                 "DATABASE_BACKUP_RETENTION_DAYS": "3"})
        self.env_patch.start()
        database.init_db()
        with database.connect() as db:
            db.execute("INSERT INTO settings(key,value) VALUES('sample','preserved')")

    def tearDown(self):
        self.env_patch.stop()
        self.db_patch.stop()
        self.temp.cleanup()

    def test_daily_backup_is_atomic_verified_and_contains_committed_data(self):
        now = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
        status = maintenance_service.run_database_maintenance(now)
        self.assertEqual(status["count"], 1)
        self.assertEqual(status["latest"], "20261207")
        backup = self.root / "private-backups" / "masih_guard_20261207.sqlite3"
        self.assertTrue(maintenance_service._integrity(backup))
        with sqlite3.connect(backup) as db:
            self.assertEqual(db.execute("SELECT value FROM settings WHERE key='sample'").fetchone()[0],
                             "preserved")
        second = maintenance_service.run_database_maintenance(now + timedelta(hours=2))
        self.assertEqual(second["count"], 1)

    def test_old_backups_are_pruned_to_configured_retention_window(self):
        folder = self.root / "private-backups"
        folder.mkdir()
        for day in ("20261201", "20261204", "20261206"):
            (folder / f"masih_guard_{day}.sqlite3").write_bytes(b"old")
        maintenance_service.run_database_maintenance(
            datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
        )
        names = sorted(p.name for p in folder.glob("masih_guard_*.sqlite3"))
        self.assertEqual(names, [
            "masih_guard_20261206.sqlite3",
            "masih_guard_20261207.sqlite3",
        ])

    def test_backup_directory_is_not_publicly_permissive_on_posix(self):
        status = maintenance_service.run_database_maintenance(
            datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
        )
        folder = self.root / "private-backups"
        if os.name == "posix":
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            backup = folder / "masih_guard_20261207.sqlite3"
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertTrue(status["directory_ready"])


    def test_latest_backup_skips_corrupted_newest_file(self):
        older = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
        maintenance_service.run_database_maintenance(older)
        folder = self.root / "private-backups"
        corrupted = folder / "masih_guard_20261208.sqlite3"
        corrupted.write_bytes(b"not a sqlite database")
        latest = maintenance_service.get_latest_backup_path()
        self.assertIsNotNone(latest)
        self.assertEqual(latest.name, "masih_guard_20261207.sqlite3")



if __name__ == "__main__":
    unittest.main()
