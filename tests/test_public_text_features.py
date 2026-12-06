import unittest

from bio_service import handle_bio_request
from font_service import font_variants
from moderation_service import handle_font_request, handle_font_callback
from group_tools_service import _welcome_html
from datetime import datetime, timezone


class DummyBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": len(self.sent)}

    def edit_message_text(self, chat_id, message_id, text, **kwargs):
        self.edited = (chat_id, message_id, text, kwargs)
        return {"message_id": message_id}

    def answer_callback(self, callback_id, text="", **kwargs):
        self.answered = (callback_id, text, kwargs)
        return True


class PublicTextFeatureTests(unittest.TestCase):
    def test_font_styles_are_200_unique_for_arbitrary_names(self):
        for value in ("ALI", "MMD", "MASIH", "AnyName42"):
            variants = font_variants(value)
            self.assertEqual(len(variants), 200)
            self.assertEqual(len({styled for _, styled in variants}), 200)
            self.assertTrue(all(styled for _, styled in variants))
            self.assertFalse(any("قاب شماره‌دار" in name for name, _ in variants))

    def test_font_request_uses_ten_item_pages_and_user_bound_callback(self):
        bot = DummyBot()
        message = {
            "chat": {"id": 123, "type": "group"},
            "from": {"id": 456},
            "text": "فونت ALI",
        }
        self.assertTrue(handle_font_request(bot, message))
        self.assertEqual(len(bot.sent), 1)
        chat_id, first_page, kwargs = bot.sent[0]
        self.assertEqual(chat_id, 123)
        self.assertIn("صفحه <b>1/20</b>", first_page)
        self.assertIn("بعدی", kwargs["reply_markup"]["inline_keyboard"][0][0]["text"])
        callback_data = kwargs["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        callback = {
            "id": "cb-1",
            "data": callback_data,
            "from": {"id": 456},
            "message": {"message_id": 1, "chat": {"id": 123, "type": "group"}},
        }
        self.assertTrue(handle_font_callback(bot, callback))
        self.assertIn("صفحه <b>2/20</b>", bot.edited[2])

    def test_font_callback_rejects_another_user(self):
        bot = DummyBot()
        handle_font_request(bot, {
            "chat": {"id": 123, "type": "private"},
            "from": {"id": 456},
            "text": "فونت MMD",
        })
        callback_data = bot.sent[0][2]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        self.assertTrue(handle_font_callback(bot, {
            "id": "cb-2",
            "data": callback_data,
            "from": {"id": 999},
            "message": {"message_id": 1, "chat": {"id": 123, "type": "private"}},
        }))
        self.assertFalse(hasattr(bot, "edited"))

    def test_custom_welcome_renders_safe_mentions_and_group_name(self):
        rendered = _welcome_html(
            {"title": "<VIP>"},
            {"id": 456, "first_name": "ALI & Co"},
            {"welcome_text": "سلام {name} به {group} ساعت {time}"},
            {"date": datetime.now(timezone.utc).timestamp()},
        )
        self.assertIn("tg://user?id=456", rendered)
        self.assertIn("ALI &amp; Co", rendered)
        self.assertIn("&lt;VIP&gt;", rendered)
        self.assertNotIn("<VIP>", rendered)

    def test_bio_request_sends_exactly_one_persian_bio(self):
        bot = DummyBot()
        handled = handle_bio_request(
            bot,
            {"chat": {"id": 123, "type": "private"}, "from": {"id": 456}, "text": "بیو"},
        )
        self.assertTrue(handled)
        self.assertEqual(len(bot.sent), 1)
        self.assertTrue(bot.sent[0][1].strip())
        self.assertNotIn("<b>", bot.sent[0][1])

    def test_bio_length_variants_each_send_one_message(self):
        for command in ("بیو کوتاه", "بیو متوسط", "بیو بلند", "یه بیو بفرست", "بیو متوسط بده"):
            bot = DummyBot()
            self.assertTrue(handle_bio_request(
                bot,
                {"chat": {"id": 123, "type": "group"}, "from": {"id": 456}, "text": command},
            ))
            self.assertEqual(len(bot.sent), 1)
            word_count = len(bot.sent[0][1].split())
            if "متوسط" in command:
                self.assertGreaterEqual(word_count, 250)
            if "بلند" in command:
                self.assertGreaterEqual(word_count, 350)


if __name__ == "__main__":
    unittest.main()
