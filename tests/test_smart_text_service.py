import unittest

from smart_text_service import intent_of, normalize_user_text, text_response


class SmartTextServiceTests(unittest.TestCase):
    def test_normalizes_persian_arabic_letters_digits_and_invisible_marks(self):
        self.assertEqual(normalize_user_text("  سَلام\u200c، كی؟ ۱۲۳ "), "سلام، کی؟ 123")

    def test_understands_common_colloquial_variants(self):
        self.assertEqual(intent_of("چجوری میخام ربات رو راه بندازم؟"), "help")

    def test_detects_common_conversation_intents(self):
        self.assertEqual(intent_of("درود بر شما"), "greeting")
        self.assertEqual(intent_of("دمت گرم"), "thanks")
        self.assertEqual(intent_of("ربات آنلاینی؟"), "status")

    def test_specific_intents_take_priority(self):
        cases = {
            "آمار گروه رو بده": "group_stats",
            "گزارش روزانه گروه": "reports",
            "تنظیمات گروه": "group_settings",
            "پنل مدیریت رو باز کن": "admin_panel",
            "این دکمه ارور میده": "troubleshooting",
            "بازی مافیا": "games",
            "ضد لینک رو فعال کن": "moderation",
            "یک قابلیت جدید اضافه کن": "feature_request",
            "تمدید اشتراک چطوریه؟": "subscription",
        }
        for phrase, expected in cases.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(intent_of(phrase), expected)

    def test_operational_intents_precede_broad_help_words(self):
        self.assertEqual(intent_of("کمک، آمار گروه رو می‌خوام"), "group_stats")
        self.assertEqual(intent_of("راهنما برای پنل مدیریت"), "admin_panel")

    def test_ambiguous_or_unknown_text_does_not_get_fake_intent(self):
        self.assertIsNone(intent_of("یک موضوع کاملاً نامرتبط و ناشناخته"))

    def test_response_is_available_only_for_supported_conversation_intents(self):
        self.assertIn("MASIH GUARD", text_response("greeting"))
        self.assertIsNone(text_response("unknown"))
        self.assertIsNone(text_response("group_stats"))


if __name__ == "__main__":
    unittest.main()
