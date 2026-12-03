import sqlite3
import tempfile
import unittest
from pathlib import Path

from diamond_wallet import (
    claim_daily, claim_first_start, get_balance, init_diamond_db,
    reward_referral, send_owner_gift, redeem_group_subscription,
)


class DiamondWalletTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "wallet.sqlite3"
        init_diamond_db(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_first_start_is_one_time(self):
        self.assertTrue(claim_first_start(self.path, "u1")["claimed"])
        self.assertFalse(claim_first_start(self.path, "u1")["claimed"])
        self.assertEqual(get_balance(self.path, "u1"), 50)

    def test_daily_reward_is_once_per_24_hours(self):
        self.assertTrue(claim_daily(self.path, "u1")["claimed"])
        self.assertFalse(claim_daily(self.path, "u1")["claimed"])
        self.assertEqual(get_balance(self.path, "u1"), 5)

    def test_referral_is_idempotent_per_new_user(self):
        reward_referral(self.path, "inviter", "new-user")
        reward_referral(self.path, "inviter", "new-user")
        self.assertEqual(get_balance(self.path, "inviter"), 50)

    def test_owner_can_gift_arbitrary_positive_amount(self):
        result = send_owner_gift(self.path, "owner", "member", 12345, "هدیه")
        self.assertEqual(result["balance"], 12345)
        with self.assertRaises(ValueError):
            send_owner_gift(self.path, "owner", "member", 0)


    def test_diamond_subscription_deducts_balance_and_extends_group(self):
        with sqlite3.connect(self.path) as db:
            db.execute("""
                CREATE TABLE groups(
                    chat_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
                    owner_id TEXT NOT NULL DEFAULT '', settings_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL, trial_started_at TEXT, trial_ends_at TEXT, access_until TEXT
                )
            """)
            db.execute("INSERT INTO groups(chat_id,created_at) VALUES('g1','2026-12-03T00:00:00+00:00')")
        from diamond_wallet import grant_diamonds
        grant_diamonds(self.path, "u1", 500, reason="test funding")
        result = redeem_group_subscription(self.path, "u1", "g1", 1)
        self.assertTrue(result["ok"])
        self.assertEqual(result["cost"], 400)
        self.assertEqual(result["balance"], 100)

    def test_wallet_schema_is_additive(self):
        with sqlite3.connect(self.path) as db:
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"diamond_wallets", "diamond_ledger", "diamond_claims", "diamond_daily_claims"} <= names)


if __name__ == "__main__":
    unittest.main()
