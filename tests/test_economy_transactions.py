import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import economy_market_service as economy


class EconomyTransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = self.temp.name + "/economy.sqlite3"
        self.path_patch = patch.object(economy, "DB_PATH", self.db_path)
        self.path_patch.start()
        self.owner_patch = patch.object(economy, "OWNER_ID", "900")
        self.owner_patch.start()
        self.username_patch = patch.object(economy, "OWNER_USERNAME", "")
        self.username_patch.start()
        economy.init_economy_market()

    def tearDown(self):
        self.username_patch.stop()
        self.owner_patch.stop()
        self.path_patch.stop()
        self.temp.cleanup()

    def test_concurrent_first_start_awards_only_once(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: economy.start_reward("100", ""), range(16)))
        with economy.db() as con:
            balance = economy.balance(con, "100")
            awards = con.execute(
                "SELECT COUNT(*) FROM mg_diamond_ledger WHERE user_id='100' AND reason='first_start'"
            ).fetchone()[0]
        self.assertEqual(balance, 50)
        self.assertEqual(awards, 1)
        self.assertEqual(sum(1 for first, _, _ in results if first), 1)

    def test_concurrent_daily_claim_awards_only_once(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: economy.daily("101"), range(16)))
        with economy.db() as con:
            balance = economy.balance(con, "101")
            awards = con.execute(
                "SELECT COUNT(*) FROM mg_diamond_ledger WHERE user_id='101' AND reason='daily_reward'"
            ).fetchone()[0]
        self.assertEqual(balance, 5)
        self.assertEqual(awards, 1)
        self.assertEqual(sum(1 for ok, _ in results if ok), 1)

    def test_concurrent_transfers_cannot_overspend(self):
        with economy.db() as con:
            economy.wallet(con, "200")
            economy.credit(con, "200", 100, "test_seed")
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: economy.transfer_diamonds("200", "201", 10), range(16)))
        successes = sum(1 for ok, _ in results if ok)
        with economy.db() as con:
            sender = economy.balance(con, "200")
            recipient = economy.balance(con, "201")
        self.assertEqual(successes, 10)
        self.assertEqual(sender, 0)
        self.assertEqual(recipient, 100)

    def test_vip_order_cannot_be_approved_twice(self):
        with economy.db() as con:
            con.execute(
                "INSERT INTO mg_vip_orders(user_id,days,price,status,created_at) VALUES('300',30,30000,'pending',?)",
                (economy.now(),),
            )
        bot = MagicMock()
        message = {"chat": {"id": 900, "type": "private"},
                   "from": {"id": 900}, "text": "/vipapprove 1"}
        until = datetime.now(timezone.utc) + timedelta(days=30)
        with patch.object(economy, "grant_access", return_value=until) as grant:
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(lambda _: economy.handle_economy_market_message(bot, dict(message)), range(2)))
        self.assertEqual(grant.call_count, 1)
        with economy.db() as con:
            row = con.execute("SELECT status FROM mg_vip_orders WHERE id=1").fetchone()
        self.assertEqual(row["status"], "approved")


if __name__ == "__main__":
    unittest.main()
