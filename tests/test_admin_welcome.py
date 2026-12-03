import unittest

from main import send_admin_welcome


class FakeBot:
    def __init__(self, fail=False):
        self.fail = fail
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        if self.fail:
            raise RuntimeError("private chat is not available")
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 1}


class AdminWelcomeTests(unittest.TestCase):
    def test_sends_polished_persian_private_welcome_and_escapes_name(self):
        bot = FakeBot()
        delivered = send_admin_welcome(bot, "12345", "<احسان>")

        self.assertTrue(delivered)
        self.assertEqual(len(bot.sent), 1)
        chat_id, message, kwargs = bot.sent[0]
        self.assertEqual(chat_id, "12345")
        self.assertIn("به جمع مدیران MASIH GUARD خوش آمدید", message)
        self.assertIn("&lt;احسان&gt;", message)
        self.assertIn("<code>12345</code>", message)
        self.assertEqual(kwargs.get("parse_mode"), "HTML")

    def test_uses_fallback_title_when_name_is_missing(self):
        bot = FakeBot()
        self.assertTrue(send_admin_welcome(bot, 77))
        self.assertIn("مدیر ارجمند", bot.sent[0][1])

    def test_private_delivery_failure_is_reported_without_crashing(self):
        bot = FakeBot(fail=True)
        self.assertFalse(send_admin_welcome(bot, "98765"))
        self.assertEqual(bot.sent, [])


if __name__ == "__main__":
    unittest.main()
