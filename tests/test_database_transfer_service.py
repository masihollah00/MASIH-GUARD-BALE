import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database
from database_transfer_service import create_database_snapshot, restore_database_snapshot_bytes


class DatabaseTransferTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "data.sqlite3"
        self.db_patch = patch("database.DB_PATH", self.db_path)
        self.db_patch.start()
        database.init_db()
        database.upsert_user("100", "member", "Member")

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def test_snapshot_contains_consistent_database_and_restore_recovers_data(self):
        snapshot = create_database_snapshot()
        try:
            data = snapshot.read_bytes()
        finally:
            snapshot.unlink(missing_ok=True)
        database.upsert_user("200", "new", "New Member")
        restored_tables = restore_database_snapshot_bytes(data)
        self.assertGreaterEqual(restored_tables, 5)
        with database.connect() as db:
            ids = {row["user_id"] for row in db.execute("SELECT user_id FROM users")}
        self.assertIn("100", ids)
        self.assertNotIn("200", ids)

    def test_restore_rejects_non_sqlite_and_oversized_data(self):
        with self.assertRaises(ValueError):
            restore_database_snapshot_bytes(b"not a database")
        with self.assertRaises(ValueError):
            restore_database_snapshot_bytes(b"x" * 100, max_bytes=10)

    def test_restore_rejects_database_without_required_tables(self):
        import sqlite3
        candidate = Path(self.temp.name) / "partial.sqlite3"
        with sqlite3.connect(candidate) as db:
            db.execute("CREATE TABLE unrelated(value TEXT)")
        with self.assertRaises(ValueError):
            restore_database_snapshot_bytes(candidate.read_bytes())


if __name__ == "__main__":
    unittest.main()
