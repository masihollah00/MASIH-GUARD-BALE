import os
import tempfile
import unittest
from datetime import datetime, timezone

import database
from global_features import (
    init_global_features_db, record_global_message, global_stats, leaderboard,
    toggle_ai_memory, ai_memory_enabled, save_ai_exchange, get_ai_context,
    create_referral_code, redeem_referral, record_runtime_poll,
    record_runtime_error, runtime_snapshot,
)


class GlobalFeaturesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_path = database.DB_PATH
        database.DB_PATH = os.path.join(self.temp.name, "global-test.sqlite3")
        with database.connect() as db:
            db.execute("""CREATE TABLE users(
                user_id TEXT PRIMARY KEY, access_until TEXT, trial_ends_at TEXT
            )""")
            db.execute("INSERT INTO users(user_id) VALUES('inviter')")
        init_global_features_db()

    def tearDown(self):
        database.DB_PATH = self.old_path
        self.temp.cleanup()

    def test_activity_and_leaderboard_are_scoped(self):
        record_global_message("group-a", "user-a", "پیام اول")
        record_global_message("group-a", "user-a", "پیام دوم")
        record_global_message("group-b", "user-b", "پیام مستقل")
        stats = global_stats("group-a")
        self.assertEqual(stats["users"], 1)
        self.assertEqual(stats["messages"], 2)
        self.assertEqual(len(leaderboard("group-a")), 1)
        self.assertEqual(leaderboard("group-a")[0]["user_id"], "user-a")

    def test_memory_is_opt_in_and_can_be_disabled(self):
        self.assertFalse(ai_memory_enabled("private-1"))
        self.assertFalse(save_ai_exchange("private-1", "u1", "سلام", "درود"))
        self.assertTrue(toggle_ai_memory("private-1"))
        self.assertTrue(save_ai_exchange("private-1", "u1", "سلام", "درود"))
        context = get_ai_context("private-1")
        self.assertEqual([item["role"] for item in context], ["user", "assistant"])
        self.assertFalse(toggle_ai_memory("private-1"))
        self.assertEqual(get_ai_context("private-1"), [])

    def test_referral_is_one_time_and_rewards_inviter(self):
        code = create_referral_code("inviter")
        record_global_message("private-new", "new-user", "/start " + code)
        result = redeem_referral("new-user", code)
        self.assertTrue(result["ok"])
        self.assertEqual(result["reward_days"], 30)
        again = redeem_referral("new-user", code)
        self.assertFalse(again["ok"])
        with database.connect() as db:
            row = db.execute("SELECT access_until FROM users WHERE user_id='inviter'").fetchone()
        self.assertIsNotNone(row["access_until"])

    def test_runtime_metrics_are_persistent(self):
        record_runtime_poll(4)
        record_runtime_error("test-error")
        metrics = runtime_snapshot()
        self.assertEqual(metrics["updates"], 4)
        self.assertEqual(metrics["errors"], 1)
        self.assertEqual(metrics["last_error"], "test-error")


if __name__ == "__main__":
    unittest.main()
