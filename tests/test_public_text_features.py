import unittest

from bio_service import handle_bio_request
from font_service import font_variants


class DummyBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": len(self.sent)}


class PublicTextFeatureTests(unittest.TestCase):
    def test_font_styles_are_200_unique_for_arbitrary_names(self):
        for value in ("ALI", "MMD", "MASIH", "AnyName42"):
            variants = font_variants(value)
            self.assertEqual(len(variants), 200)
            self.assertEqual(len({styled for _, styled in variants}), 200)
            self.assertTrue(all(styled for _, styled in variants))
            self.assertFalse(any("قاب شماره‌دار" in name for name, _ in variants))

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
        for command in ("بیو کوتاه", "بیو متوسط", "بیو بلند"):
            bot = DummyBot()
            self.assertTrue(handle_bio_request(
                bot,
                {"chat": {"id": 123, "type": "group"}, "from": {"id": 456}, "text": command},
            ))
            self.assertEqual(len(bot.sent), 1)


if __name__ == "__main__":
    unittest.main()
