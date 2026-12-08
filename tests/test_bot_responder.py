import unittest

from bot_responder import extract_addressed_text, reply_for_text


class NativeBotResponderTests(unittest.TestCase):
    def test_private_message_is_always_eligible(self):
        message = {
            "text": "سلام",
            "chat": {"id": 10, "type": "private"},
            "from": {"id": 10},
        }
        self.assertEqual(extract_addressed_text(message), "سلام")

    def test_private_bare_bot_call_becomes_greeting(self):
        message = {
            "text": "ربات",
            "chat": {"id": 10, "type": "private"},
            "from": {"id": 10},
        }
        self.assertEqual(extract_addressed_text(message), "سلام")

    def test_private_bot_prefix_is_removed(self):
        message = {
            "text": "ربات راهنمایی کن",
            "chat": {"id": 10, "type": "private"},
            "from": {"id": 10},
        }
        self.assertEqual(extract_addressed_text(message), "راهنمایی کن")

    def test_group_requires_direct_address(self):
        message = {
            "text": "سلام دوستان",
            "chat": {"id": -10, "type": "group"},
            "from": {"id": 20},
        }
        self.assertIsNone(extract_addressed_text(message))

    def test_group_name_prefix_is_recognized(self):
        message = {
            "text": "ربات سلام، خوبی؟",
            "chat": {"id": -10, "type": "group"},
            "from": {"id": 20},
        }
        self.assertEqual(extract_addressed_text(message), "سلام، خوبی؟")

    def test_group_mention_is_recognized(self):
        message = {
            "text": "@Masihgardbot چه قابلیت‌هایی داری؟",
            "chat": {"id": -10, "type": "supergroup"},
            "from": {"id": 20},
        }
        self.assertEqual(extract_addressed_text(message), "چه قابلیت‌هایی داری؟")

    def test_reply_to_this_bot_is_recognized(self):
        message = {
            "text": "یک سؤال دارم",
            "chat": {"id": -10, "type": "group"},
            "from": {"id": 20},
            "reply_to_message": {"from": {"id": 99, "is_bot": True, "username": "Masihgardbot"}},
        }
        self.assertEqual(extract_addressed_text(message), "یک سؤال دارم")

    def test_reply_to_other_bot_is_not_recognized(self):
        message = {
            "text": "یک سؤال دارم",
            "chat": {"id": -10, "type": "group"},
            "from": {"id": 20},
            "reply_to_message": {"from": {"id": 98, "is_bot": True, "username": "OtherBot"}},
        }
        self.assertIsNone(extract_addressed_text(message))

    def test_greeting_gets_native_reply(self):
        answer = reply_for_text("سلام، خوبی؟")
        self.assertIn("MASIH GUARD", answer)
        self.assertIn("سلام", answer)

    def test_subscription_keyword_gets_specific_subscription_answer(self):
        answer = reply_for_text("اشتراک")
        self.assertIn("۳۰روزه", answer)
        self.assertIn("/status", answer)
        self.assertIn("/grant_group", answer)
        self.assertNotIn("موتور پاسخ‌گوی داخلی", answer)

    def test_renewal_keyword_gets_subscription_guidance(self):
        answer = reply_for_text("تمدید اشتراک چطوریه؟")
        self.assertIn("@masih_Hack", answer)
        self.assertIn("/grant USER_ID DAYS", answer)

    def test_owner_reply_ends_with_requested_suffix(self):
        answer = reply_for_text("سلام", owner=True)
        self.assertTrue(answer.rstrip().endswith("سازنده جون"))

    def test_non_owner_reply_does_not_get_owner_suffix(self):
        answer = reply_for_text("سلام", owner=False)
        self.assertFalse(answer.rstrip().endswith("سازنده جون"))

    def test_unknown_question_gets_transparent_offline_fallback(self):
        answer = reply_for_text("یک موضوع خارج از اطلاعات ربات")
        self.assertIn("موتور پاسخ‌گوی داخلی", answer)
        self.assertIn("هوش مصنوعی", answer)

    def test_group_stats_question_routes_to_real_documented_command(self):
        answer = reply_for_text("آمار گروه رو می‌خوام")
        self.assertIn("آمار گروه", answer)
        self.assertIn("داده‌هایی", answer)

    def test_reports_question_routes_to_group_report_commands(self):
        answer = reply_for_text("گزارش روزانه گروه")
        self.assertIn("داشبورد", answer)
        self.assertIn("رشد گروه", answer)

    def test_admin_panel_question_explains_group_scope_and_permissions(self):
        answer = reply_for_text("پنل مدیریت رو باز کن")
        self.assertIn("پنل", answer)
        self.assertIn("مدیران", answer)

    def test_troubleshooting_does_not_claim_a_fix(self):
        answer = reply_for_text("این دکمه ارور میده")
        self.assertIn("متن کامل خطا", answer)
        self.assertIn("موفق اعلام نمی‌کنم", answer)

    def test_feature_request_is_not_misrepresented_as_implemented(self):
        answer = reply_for_text("یک قابلیت جدید اضافه کن")
        self.assertIn("پیشنهادت", answer)
        self.assertIn("پیاده‌سازی", answer)

    def test_ai_answer_discloses_provider_configuration_requirement(self):
        answer = reply_for_text("هوش مصنوعی داری؟")
        self.assertIn("کلید API", answer)


if __name__ == "__main__":
    unittest.main()
