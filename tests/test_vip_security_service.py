import unittest
from unittest.mock import patch

import vip_security_service as vip


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": len(self.sent)}


class VipCustomFilterTests(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        self.bot = FakeBot()
        self.p_get = patch.object(vip, "get_group_settings", side_effect=lambda _chat: dict(self.settings))
        self.p_set = patch.object(vip, "set_group_settings", side_effect=self._save)
        self.p_admin = patch.object(vip, "is_group_admin", return_value=True)
        self.p_vip = patch.object(vip, "group_vip_active", return_value=True)
        for item in (self.p_get, self.p_set, self.p_admin, self.p_vip):
            item.start()
            self.addCleanup(item.stop)

    def _save(self, _chat, value):
        self.settings = dict(value)

    def _message(self, text):
        return {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 7},
            "text": text,
        }

    def test_normalization_handles_persian_arabic_digits_and_spacing(self):
        self.assertEqual(vip.normalize_term("  نمونه  ۱۲ كلمه "), "نمونه 12 کلمه")

    def test_blocked_phrase_is_detected_case_and_space_insensitively(self):
        self.settings = {"vip_custom_filter": {"blocked": ["کلمه ممنوع"], "allowed": []}}
        self.assertEqual(vip.custom_violation(-100, "این یک کلمه   ممنوع است"), "کلمه ممنوع")

    def test_allowlisted_phrase_bypasses_only_custom_filter(self):
        self.settings = {"vip_custom_filter": {"blocked": ["تبلیغ"], "allowed": ["تبلیغ رسمی گروه"]}}
        self.assertIsNone(vip.custom_violation(-100, "تبلیغ رسمی گروه"))
        self.assertEqual(vip.custom_violation(-100, "تبلیغ ناشناس"), "تبلیغ")

    def test_admin_can_add_and_remove_blocked_phrase(self):
        self.assertTrue(vip.handle_vip_filter_command(self.bot, self._message("افزودن واژه ممنوع نمونه")))
        self.assertEqual(self.settings["vip_custom_filter"]["blocked"], ["نمونه"])
        self.assertTrue(vip.handle_vip_filter_command(self.bot, self._message("حذف واژه ممنوع نمونه")))
        self.assertEqual(self.settings["vip_custom_filter"]["blocked"], [])

    def test_non_admin_cannot_change_filter(self):
        with patch.object(vip, "is_group_admin", return_value=False):
            self.assertTrue(vip.handle_vip_filter_command(self.bot, self._message("افزودن واژه ممنوع نمونه")))
        self.assertNotIn("vip_custom_filter", self.settings)
        self.assertIn("مدیر تأییدشده", self.bot.sent[-1][1])

    def test_expired_vip_cannot_change_filter(self):
        with patch.object(vip, "group_vip_active", return_value=False):
            self.assertTrue(vip.handle_vip_filter_command(self.bot, self._message("افزودن واژه ممنوع نمونه")))
        self.assertNotIn("vip_custom_filter", self.settings)
        self.assertIn("اشتراک فعال VIP", self.bot.sent[-1][1])

    def test_expired_vip_does_not_apply_saved_custom_blocklist(self):
        self.settings = {"vip_custom_filter": {"blocked": ["نمونه"], "allowed": []}}
        with patch.object(vip, "group_vip_active", return_value=False):
            self.assertIsNone(vip.custom_violation(-100, "نمونه پیام"))

    def test_emergency_mode_requires_admin_and_active_vip(self):
        msg = self._message("حالت اضطراری روشن")
        self.assertTrue(vip.handle_vip_emergency_command(self.bot, msg))
        self.assertTrue(self.settings["vip_emergency_mode"])
        with patch.object(vip, "group_vip_active", return_value=False):
            self.assertTrue(vip.handle_vip_emergency_command(self.bot, msg))
        with patch.object(vip, "is_group_admin", return_value=False):
            self.assertTrue(vip.handle_vip_emergency_command(self.bot, msg))
        self.assertTrue(self.settings["vip_emergency_mode"])

    def test_emergency_status_does_not_mutate_settings(self):
        self.settings = {"vip_emergency_mode": True}
        self.assertTrue(vip.handle_vip_emergency_command(self.bot, self._message("وضعیت حالت اضطراری")))
        self.assertTrue(self.settings["vip_emergency_mode"])

    def test_duplicate_and_oversized_terms_are_rejected(self):
        self.assertTrue(vip.handle_vip_filter_command(self.bot, self._message("افزودن واژه ممنوع نمونه")))
        self.assertTrue(vip.handle_vip_filter_command(self.bot, self._message("افزودن واژه ممنوع نمونه")))
        self.assertEqual(len(self.settings["vip_custom_filter"]["blocked"]), 1)
        self.assertTrue(vip.handle_vip_filter_command(self.bot, self._message("افزودن واژه ممنوع " + "x" * 81)))
        self.assertEqual(len(self.settings["vip_custom_filter"]["blocked"]), 1)


if __name__ == "__main__":
    unittest.main()
