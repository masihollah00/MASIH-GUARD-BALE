import unittest
from unittest.mock import patch, MagicMock

from economy_market_service import _market_intent, market_one, handle_economy_market_message


class MarketIntentTests(unittest.TestCase):
    def test_natural_language_market_requests(self):
        cases = {
            "ارز بفرست": ("all", ""),
            "قیمت ارز": ("all", ""),
            "قیمت": ("all", ""),
            "لیر": ("one", "try"),
            "قیمت لیر": ("one", "try"),
            "لیر بفرست": ("one", "try"),
            "تون": ("one", "ton"),
            "قیمت تون": ("one", "ton"),
            "طلا": ("one", "gold"),
            "قیمت بازار طلا": ("one", "gold"),
            "قیمت دلار": ("one", "usd"),
            "/market": ("all", ""),
            "/market try": ("one", "try"),
        }
        for phrase, expected in cases.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(_market_intent(phrase), expected)

    def test_non_market_message_is_ignored(self):
        self.assertIsNone(_market_intent("سلام خوبی؟"))

    @patch("economy_market_service.http.get")
    def test_lira_uses_reference_fx_rate_and_labels_it(self, get):
        response = MagicMock()
        response.json.return_value = {"result": "success", "time_last_update_utc": "Thu, 03 Dec 2026 00:00:01 +0000", "rates": {"TRY": 42.5}}
        get.return_value = response
        result = market_one("try")
        self.assertIn("42.5000 TRY", result)
        self.assertIn("ExchangeRate-API", result)
        self.assertIn("بازار آزاد ایران", result)

    @patch("economy_market_service.http.get")
    def test_gold_is_explicitly_global_not_iran_18k(self, get):
        response = MagicMock()
        response.json.return_value = {"price": 2650.0}
        get.return_value = response
        result = market_one("gold")
        self.assertIn("2,650.00 USD", result)
        self.assertIn("طلای جهانی", result)
        self.assertIn("طلای ۱۸ عیار بازار ایران", result)


    @patch("economy_market_service.http.get")
    def test_dirham_uses_supported_reference_currency_feed(self, get):
        response = MagicMock()
        response.json.return_value = {"result": "success", "time_last_update_utc": "Thu, 03 Dec 2026 00:00:01 +0000", "rates": {"AED": 3.67}}
        get.return_value = response
        result = market_one("aed")
        self.assertIn("3.6700 AED", result)
        self.assertIn("ExchangeRate-API", result)

    @patch("economy_market_service.market_all", return_value="MARKET")
    @patch("economy_market_service.send")
    def test_user_can_request_all_rates_naturally(self, send_mock, _market_all):
        message = {"chat": {"id": 9, "type": "private"}, "from": {"id": 7}, "text": "ارز بفرست"}
        self.assertTrue(handle_economy_market_message(MagicMock(), message))
        send_mock.assert_called_once_with(unittest.mock.ANY, 9, "MARKET")


if __name__ == "__main__":
    unittest.main()
