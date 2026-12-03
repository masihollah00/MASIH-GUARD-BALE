import tempfile
import unittest
from pathlib import Path

from owner_payments import (
    PLANS, approve_and_extend_group, create_request, decide_request, get_request, init_owner_payments_db,
)


class OwnerPaymentRequestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "payments.sqlite3"
        init_owner_payments_db(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_exact_three_cash_plans(self):
        self.assertEqual([PLANS[i]["amount_toman"] for i in (1, 2, 3)], [30000, 60000, 90000])
        self.assertEqual([PLANS[i]["days"] for i in (1, 2, 3)], [30, 60, 90])

    def test_request_is_created_pending_and_can_be_approved_once(self):
        request_id = create_request(self.path, "user-1", "group-1", 2)
        row = get_request(self.path, request_id)
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["amount_toman"], 60000)
        self.assertTrue(decide_request(self.path, request_id, "owner-1", "approved", "verified"))
        self.assertFalse(decide_request(self.path, request_id, "owner-1", "approved"))
        self.assertEqual(get_request(self.path, request_id)["status"], "approved")

    def test_invalid_plan_rejected(self):
        with self.assertRaises(ValueError):
            create_request(self.path, "user-1", "group-1", 4)

    def test_owner_approval_atomically_extends_group_once(self):
        import sqlite3
        from datetime import datetime, timezone
        with sqlite3.connect(self.path) as db:
            db.execute("""
                CREATE TABLE groups(
                    chat_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
                    owner_id TEXT NOT NULL DEFAULT '', settings_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL, trial_started_at TEXT, trial_ends_at TEXT, access_until TEXT
                )
            """)
            db.execute("INSERT INTO groups(chat_id,created_at) VALUES('group-1','2026-12-01T00:00:00+00:00')")
        request_id = create_request(self.path, "user-1", "group-1", 1)
        approved = approve_and_extend_group(self.path, request_id, "owner-1")
        self.assertIsNotNone(approved)
        self.assertEqual(approved["days"], 30)
        self.assertIsNone(approve_and_extend_group(self.path, request_id, "owner-1"))
        row = get_request(self.path, request_id)
        self.assertEqual(row["status"], "approved")
        with sqlite3.connect(self.path) as db:
            access_until = db.execute("SELECT access_until FROM groups WHERE chat_id='group-1'").fetchone()[0]
        self.assertGreater(datetime.fromisoformat(access_until), datetime.now(timezone.utc))

    def test_repeated_tap_reuses_pending_request_and_new_plan_supersedes(self):
        first_id = create_request(self.path, "user-1", "group-1", 1)
        repeated_id = create_request(self.path, "user-1", "group-1", 1)
        self.assertEqual(first_id, repeated_id)
        second_id = create_request(self.path, "user-1", "group-1", 2)
        self.assertNotEqual(first_id, second_id)
        self.assertEqual(get_request(self.path, first_id)["status"], "superseded")
        self.assertEqual(get_request(self.path, second_id)["status"], "pending")


if __name__ == "__main__":
    unittest.main()
