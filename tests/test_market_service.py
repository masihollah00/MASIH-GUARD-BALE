import os
import tempfile
import unittest
from unittest.mock import Mock, patch

import database
import market_service as market


class MarketServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_path = database.DB_PATH
        database.DB_PATH = os.path.join(self.temp.name, "market-test.sqlite3")
        with database.connect() as db:
            db.execute("CREATE TABLE groups(chat_id TEXT PRIMARY KEY, access_until TEXT, trial_ends_at TEXT)")
        market.init_market_db()

    def tearDown(self):
        database.DB_PATH = self.old_path
        self.temp.cleanup()

    def test_market_requires_paid_group_access_not_free_trial(self):
        from datetime import datetime, timedelta, timezone
        paid = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        trial = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        expired = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        with database.connect() as db:
            db.execute("INSERT INTO groups VALUES(?,?,?)", ("paid", paid, None))
            db.execute("INSERT INTO groups VALUES(?,?,?)", ("trial", None, trial))
            db.execute("INSERT INTO groups VALUES(?,?,?)", ("expired", expired, None))
        self.assertTrue(market.group_vip_active("paid"))
        self.assertFalse(market.group_vip_active("trial"))
        self.assertFalse(market.group_vip_active("expired"))
        self.assertFalse(market.group_vip_active("unknown"))

    def test_group_market_setting_defaults_on_and_can_toggle(self):
        self.assertTrue(market.market_enabled("-1001"))
        self.assertFalse(market.toggle_market_enabled("-1001"))
        self.assertFalse(market.market_enabled("-1001"))
        self.assertTrue(market.toggle_market_enabled("-1001"))

    def test_auto_reply_rate_limit_is_per_chat(self):
        self.assertTrue(market.allow_market_reply("-1001", cooldown=45))
        self.assertFalse(market.allow_market_reply("-1001", cooldown=45))
        self.assertTrue(market.allow_market_reply("-1002", cooldown=45))

    def test_persian_and_english_crypto_aliases_are_detected(self):
        ton = market.detect_market_query("قیمت تون چنده؟")
        self.assertTrue(ton["requested"])
        self.assertIn("the-open-network", ton["crypto"])
        btc = market.detect_market_query("BTC price")
        self.assertIn("bitcoin", btc["crypto"])

    def test_gold_and_free_market_dollar_requests_are_detected(self):
        gold = market.detect_market_query("قیمت طلای ۱۸ عیار")
        dollar = market.detect_market_query("نرخ دلار آزاد")
        self.assertTrue(gold["gold"])
        self.assertTrue(dollar["dollar"])

    def test_coin_gecko_response_parses_price_and_24h_change(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = [{
            "id": "bitcoin", "current_price": 123.45,
            "price_change_percentage_24h": 2.5,
            "total_volume": 1000, "market_cap": 2000,
            "last_updated": "2026-12-03T10:00:00Z",
        }]
        with patch.object(market.requests, "get", return_value=response):
            quotes = market._fetch_crypto()
        self.assertEqual(quotes["bitcoin"]["price"], 123.45)
        self.assertEqual(quotes["bitcoin"]["change"], 2.5)

    def test_talasanj_response_parses_gold_and_usd_in_toman(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "updated_at": "2026-12-03T10:00:00Z",
            "prices": {
                "gram18": {"price": 25000000, "change_pct": 1.2},
                "usd": {"price": 300000, "change_pct": -0.3},
            },
        }
        with patch.object(market.requests, "get", return_value=response) as get:
            with patch.dict(os.environ, {"TALASANJ_API_KEY": "test-key"}):
                quotes = market._fetch_iran()
        self.assertEqual(quotes["gold_18"]["price"], 25000000)
        self.assertEqual(quotes["usd"]["change"], -0.3)
        self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer test-key")

    def test_keyless_iran_feed_uses_conservative_two_hour_fetch_window(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(market, "_provider_snapshot") as snapshot:
            snapshot.side_effect = [
                {"quotes": {"bitcoin": {}}, "cached": False, "stale": False},
                {"quotes": {"gold_18": {}}, "cached": False, "stale": False},
            ]
            market.market_snapshot()
        self.assertEqual(snapshot.call_args_list[1].kwargs["cache_seconds"], 7200)
        self.assertEqual(snapshot.call_args_list[1].kwargs["force_cooldown"], 7200)

    def test_format_marks_provider_outage_and_attributes_iran_source(self):
        snapshot = {
            "crypto": {"quotes": {"bitcoin": {"price": 100, "change": 1.0}}},
            "iran": {"quotes": {}, "unavailable": True},
            "updated_at": "2026-12-03T10:00:00+00:00",
        }
        rendered = market.format_market_message(snapshot, selected=["bitcoin"], include_gold=True, include_dollar=True)
        self.assertIn("بیت‌کوین", rendered)
        self.assertIn("منبع نرخ ایران", rendered)
        self.assertIn("TALASANJ_API_KEY", rendered)
        self.assertIn("ساختگی نمایش داده نمی‌شود", rendered)

    def test_cache_is_persisted_by_provider_and_asset(self):
        market._write_cache("coingecko", {
            "bitcoin": {"price": 50, "change": 0.4, "last_updated": market._stamp()},
        })
        cached = market._read_cache("coingecko")
        self.assertEqual(cached["bitcoin"]["price"], 50)
        self.assertIsNotNone(market._last_fetch("coingecko"))


if __name__ == "__main__":
    unittest.main()
