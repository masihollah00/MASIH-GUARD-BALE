import unittest
from unittest.mock import patch

import main


class FakeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": "<img src=x onerror=alert(1)>"}}]}


class AssistantRoutingTests(unittest.TestCase):
    def test_external_ai_html_is_escaped_before_html_message_delivery(self):
        with patch.object(main, "AI_API_KEY", "test-key"), \
             patch.object(main, "AI_BASE_URL", "https://example.invalid/v1"), \
             patch.object(main, "AI_MODEL", "test-model"), \
             patch.object(main.requests, "post", return_value=FakeResponse()):
            answer = main.ask_ai("یک سؤال عمومی و خارج از دانش محلی")

        self.assertIn("&lt;img", answer)
        self.assertIn("&gt;", answer)
        self.assertNotIn("<img", answer)

    def test_owner_suffix_is_applied_by_numeric_id_and_username(self):
        with patch.object(main, "OWNER_ID", 123), patch.object(main, "OWNER_USERNAME", "masih_Hack"):
            by_id = main._append_owner_suffix("پاسخ", {"username": "someone"}, 123)
            by_username = main._append_owner_suffix("پاسخ", {"username": "Masih_Hack"}, 999)
            self.assertTrue(by_id.endswith("سازنده جون"))
            self.assertTrue(by_username.endswith("سازنده جون"))

    def test_non_owner_does_not_receive_owner_suffix(self):
        with patch.object(main, "OWNER_ID", 123), patch.object(main, "OWNER_USERNAME", "masih_Hack"):
            answer = main._append_owner_suffix("پاسخ", {"username": "another_user"}, 999)
        self.assertEqual(answer, "پاسخ")


if __name__ == "__main__":
    unittest.main()
