import sqlite3
import tempfile
import unittest
from pathlib import Path

from vip_billing import init_billing_db, list_orders


class VipBillingStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "masih_guard.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def test_billing_schema_initializes_idempotently(self):
        # A legacy groups table must remain intact when billing is added.
        with sqlite3.connect(self.db_path) as db:
            db.execute("""
                CREATE TABLE groups (
                    chat_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    owner_id TEXT NOT NULL DEFAULT '',
                    settings_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    trial_started_at TEXT,
                    trial_ends_at TEXT,
                    access_until TEXT
                )
            """)
            db.execute(
                "INSERT INTO groups(chat_id,title,owner_id,settings_json,created_at) VALUES(?,?,?,?,?)",
                ("-100", "گروه آزمایشی", "", "{}", "2026-12-03T00:00:00+00:00"),
            )

        init_billing_db(self.db_path)
        init_billing_db(self.db_path)

        with sqlite3.connect(self.db_path) as db:
            names = {
                row[0] for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            group = db.execute(
                "SELECT chat_id,title FROM groups WHERE chat_id='-100'"
            ).fetchone()

        self.assertIn("vip_orders", names)
        self.assertEqual(group, ("-100", "گروه آزمایشی"))
        self.assertEqual(list_orders(self.db_path), [])

    def test_order_table_has_status_and_amount_constraints(self):
        init_billing_db(self.db_path)
        with sqlite3.connect(self.db_path) as db:
            columns = {
                row[1] for row in db.execute("PRAGMA table_info(vip_orders)")
            }
        self.assertTrue({"order_id", "authority", "amount_toman", "amount_rial", "status"} <= columns)


if __name__ == "__main__":
    unittest.main()
