import unittest
from unittest.mock import patch

import group_controls


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return True

    def set_chat_title(self, chat_id, title):
        return True

    def get_chat(self, chat_id):
        return {"permissions": dict(getattr(self, "permissions", {
            "can_send_messages": True,
            "can_send_media_messages": True,
            "can_send_link_message": True,
            "can_send_forwarded_message": True,
            "can_reply_to_story": True,
            "can_add_story": True,
        }))}

    def set_chat_permissions(self, chat_id, permissions):
        self.permissions = dict(permissions)
        self.permission_calls = getattr(self, "permission_calls", [])
        self.permission_calls.append((chat_id, dict(permissions)))
        return True


class GroupFloodControlTests(unittest.TestCase):
    def setUp(self):
        self.bot = FakeBot()
        self.message = {
            "chat": {"id": -900, "type": "supergroup"},
            "from": {"id": 77, "first_name": "Admin"},
            "text": "",
        }

    def test_admin_can_add_list_and_remove_trusted_domain(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), \
             patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), \
             patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), \
             patch.object(group_controls, "log_action"):
            self.message["text"] = "مجاز کردن دامنه https://www.Example.com/path"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_allowed_domains"], ["example.com"])
            self.message["text"] = "دامنه‌های مجاز"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("example.com", self.bot.sent[-1][1])
            self.message["text"] = "حذف دامنه مجاز example.com"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_allowed_domains"], [])

    def test_invalid_or_excessive_domain_is_rejected(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), \
             patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), \
             patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)):
            self.message["text"] = "مجاز کردن دامنه not a domain"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("دامنه معتبر نیست", self.bot.sent[-1][1])
        self.assertNotIn("moderation_allowed_domains", state)

    def test_non_admin_cannot_change_trusted_domains(self):
        with patch.object(group_controls, "is_group_admin", return_value=False):
            self.message["text"] = "مجاز کردن دامنه example.com"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("فقط برای مالک یا مدیر", self.bot.sent[-1][1])

    def test_admin_can_save_and_read_flood_limits(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), \
             patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), \
             patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), \
             patch.object(group_controls, "log_action"):
            self.message["text"] = "تنظیم ضدفلود ۵ ۱۰"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_flood_limit"], 5)
            self.assertEqual(state["moderation_flood_window_seconds"], 10)
            self.assertTrue(state["moderation_filters"]["flood"])
            self.message["text"] = "وضعیت ضدفلود"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("۵", self.bot.sent[-1][1])
        self.assertIn("۱۰", self.bot.sent[-1][1])

    def test_non_admin_cannot_change_flood_limits(self):
        with patch.object(group_controls, "is_group_admin", return_value=False):
            self.message["text"] = "تنظیم ضدفلود ۵ ۱۰"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("فقط برای مالک یا مدیر", self.bot.sent[-1][1])

    def test_invalid_flood_limits_are_rejected(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), \
             patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)):
            self.message["text"] = "تنظیم ضدفلود ۲ ۴"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("۳ تا ۲۰", self.bot.sent[-1][1])
        self.assertNotIn("moderation_flood_limit", state)

    def test_reset_restores_default_threshold(self):
        state = {"moderation_flood_limit": 4, "moderation_flood_window_seconds": 12}
        with patch.object(group_controls, "is_group_admin", return_value=True), \
             patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), \
             patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), \
             patch.object(group_controls, "log_action"):
            self.message["text"] = "بازنشانی ضدفلود"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertEqual(state["moderation_flood_limit"], 8)
        self.assertEqual(state["moderation_flood_window_seconds"], 6)
        self.assertTrue(state["moderation_filters"]["flood"])

    def test_admin_can_configure_and_read_duplicate_window(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), \
             patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), \
             patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), \
             patch.object(group_controls, "log_action"):
            self.message["text"] = "تنظیم ضدتکرار ۳۰"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_duplicate_window_seconds"], 30)
            self.assertTrue(state["moderation_filters"]["duplicate"])
            self.message["text"] = "وضعیت ضدتکرار"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("۳۰", self.bot.sent[-1][1])

    def test_duplicate_window_rejects_out_of_range_and_requires_admin(self):
        with patch.object(group_controls, "is_group_admin", return_value=True), \
             patch.object(group_controls, "get_group_settings", return_value={}):
            self.message["text"] = "تنظیم ضدتکرار ۳"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("۵ تا ۱۲۰", self.bot.sent[-1][1])
        with patch.object(group_controls, "is_group_admin", return_value=False):
            self.message["text"] = "تنظیم ضدتکرار ۳۰"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("فقط برای مالک یا مدیر", self.bot.sent[-1][1])

    def test_duplicate_window_reset_restores_default(self):
        state = {"moderation_duplicate_window_seconds": 45}
        with patch.object(group_controls, "is_group_admin", return_value=True), \
             patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), \
             patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), \
             patch.object(group_controls, "log_action"):
            self.message["text"] = "بازنشانی ضدتکرار"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertEqual(state["moderation_duplicate_window_seconds"], 20)



    def test_advertising_report_is_admin_only(self):
        with patch.object(group_controls, "is_group_admin", return_value=False):
            self.message["text"] = "گزارش تبلیغات"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("فقط برای مالک یا مدیر", self.bot.sent[-1][1])


    def test_advertising_exemption_requires_reply_and_is_admin_only(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), patch.object(group_controls, "log_action"):
            self.message["text"] = "استثنا تبلیغات"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("ریپلای", self.bot.sent[-1][1])
            self.message["reply_to_message"] = {"from": {"id": 88, "first_name": "Member"}}
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_ad_exempt_users"], ["88"])
            self.message["text"] = "فهرست استثنا تبلیغات"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("88", self.bot.sent[-1][1])
            self.message["text"] = "حذف استثنا تبلیغات"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_ad_exempt_users"], [])

    def test_advertising_exemption_cannot_be_changed_by_non_admin(self):
        with patch.object(group_controls, "is_group_admin", return_value=False):
            self.message["text"] = "استثنا تبلیغات"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("فقط برای مالک یا مدیر", self.bot.sent[-1][1])


    def test_slowmode_admin_can_configure_status_and_disable(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), patch.object(group_controls, "log_action"):
            self.message["text"] = "تنظیم حالت آهسته ۱۵"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_slowmode_seconds"], 15)
            self.message["text"] = "وضعیت حالت آهسته"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("۱۵", self.bot.sent[-1][1])
            self.message["text"] = "خاموشی حالت آهسته"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_slowmode_seconds"], 0)

    def test_slowmode_rejects_out_of_range_and_non_admin(self):
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", return_value={}):
            self.message["text"] = "تنظیم حالت آهسته ۲"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("۳ تا ۳۰۰", self.bot.sent[-1][1])
        with patch.object(group_controls, "is_group_admin", return_value=False):
            self.message["text"] = "تنظیم حالت آهسته ۱۵"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("فقط برای مالک یا مدیر", self.bot.sent[-1][1])


    def test_media_locks_can_be_set_read_and_removed_by_admin(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), patch.object(group_controls, "log_action"):
            self.message["text"] = "قفل عکس"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertTrue(state["moderation_media_locks"]["photo"])
            self.message["text"] = "وضعیت قفل رسانه"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("عکس", self.bot.sent[-1][1])
            self.message["text"] = "باز کردن قفل عکس"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertFalse(state["moderation_media_locks"]["photo"])

    def test_trusted_users_are_reply_managed_and_admin_only(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), patch.object(group_controls, "log_action"):
            self.message["text"] = "اعتماد کاربر"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("ریپلای", self.bot.sent[-1][1])
            self.message["reply_to_message"] = {"from": {"id": 88}}
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_trusted_users"], ["88"])
            self.message["text"] = "فهرست کاربران معتمد"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("88", self.bot.sent[-1][1])
            self.message["text"] = "لغو اعتماد کاربر"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_trusted_users"], [])

    def test_trusted_user_commands_are_admin_only(self):
        with patch.object(group_controls, "is_group_admin", return_value=False):
            self.message["text"] = "اعتماد کاربر"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("فقط برای مالک یا مدیر", self.bot.sent[-1][1])


    def test_forward_location_and_contact_locks_are_admin_configurable(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), patch.object(group_controls, "log_action"):
            for command, key in (("قفل فوروارد", "forward"), ("قفل موقعیت", "location"), ("قفل مخاطب", "contact")):
                self.message["text"] = command
                self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
                self.assertTrue(state["moderation_media_locks"][key])
            self.message["text"] = "وضعیت قفل محتوا"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("فوروارد", self.bot.sent[-1][1])
            self.message["text"] = "باز کردن قفل فوروارد"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertFalse(state["moderation_media_locks"]["forward"])



    def test_admin_can_configure_mention_and_hashtag_thresholds(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), patch.object(group_controls, "log_action"):
            for command, key, value in (("تنظیم ضدمنشن ۳", "mention_spam", 3), ("تنظیم ضد هشتگ ۶", "hashtag_spam", 6)):
                self.message["text"] = command
                self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
                self.assertEqual(state["moderation_spam_limits"][key], value)
            self.message["text"] = "وضعیت ضدمنشن"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("3", self.bot.sent[-1][1])
            self.message["text"] = "بازنشانی ضد هشتگ"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_spam_limits"]["hashtag_spam"], 8)

    def test_spam_threshold_commands_reject_out_of_range_and_non_admin(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", return_value={}), patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), patch.object(group_controls, "log_action"):
            self.message["text"] = "تنظیم ضدمنشن ۱"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("بین 2 تا 20", self.bot.sent[-1][1])
        with patch.object(group_controls, "is_group_admin", return_value=False):
            self.message["text"] = "تنظیم ضد هشتگ ۹"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertNotIn("moderation_spam_limits", state)



    def test_admin_can_configure_emoji_and_caps_thresholds(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), patch.object(group_controls, "log_action"):
            for command, key, value in (("تنظیم ضدایموجی ۱۲", "emoji_spam", 12), ("تنظیم ضدکپس ۱۰", "caps_spam", 10)):
                self.message["text"] = command
                self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
                self.assertEqual(state["moderation_spam_limits"][key], value)
            self.message["text"] = "وضعیت ضدایموجی"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("12", self.bot.sent[-1][1])
            self.message["text"] = "بازنشانی ضدکپس"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_spam_limits"]["caps_spam"], 20)

    def test_emoji_and_caps_threshold_commands_validate_and_require_admin(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", return_value={}), patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), patch.object(group_controls, "log_action"):
            self.message["text"] = "تنظیم ضدایموجی ۲"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("بین 4 تا 100", self.bot.sent[-1][1])
        with patch.object(group_controls, "is_group_admin", return_value=False):
            self.message["text"] = "تنظیم ضدکپس ۱۲"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertNotIn("moderation_spam_limits", state)



    def test_admin_can_configure_phone_and_email_spam_thresholds(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), patch.object(group_controls, "log_action"):
            for command, key, value in (("تنظیم ضدشماره ۲", "phone_spam", 2), ("تنظیم ضدایمیل ۴", "email_spam", 4)):
                self.message["text"] = command
                self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
                self.assertEqual(state["moderation_spam_limits"][key], value)
            self.message["text"] = "وضعیت ضدشماره"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("2", self.bot.sent[-1][1])
            self.message["text"] = "بازنشانی ضدایمیل"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(state["moderation_spam_limits"]["email_spam"], 2)

    def test_phone_and_email_threshold_commands_validate_and_require_admin(self):
        state = {}
        with patch.object(group_controls, "is_group_admin", return_value=True), patch.object(group_controls, "get_group_settings", return_value={}), patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), patch.object(group_controls, "log_action"):
            self.message["text"] = "تنظیم ضدایمیل ۱"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("بین 2 تا 10", self.bot.sent[-1][1])
        with patch.object(group_controls, "is_group_admin", return_value=False):
            self.message["text"] = "تنظیم ضدشماره ۵"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertNotIn("moderation_spam_limits", state)


if __name__ == "__main__":
    unittest.main()

    def test_group_wide_lock_and_unlock_restore_exact_previous_permissions(self):
        state = {}
        original = {
            "can_send_messages": True,
            "can_send_media_messages": True,
            "can_send_link_message": True,
            "can_send_forwarded_message": False,
            "can_reply_to_story": True,
            "can_add_story": True,
        }
        self.bot.permissions = dict(original)
        with patch.object(group_controls, "is_group_admin", return_value=True), \
             patch.object(group_controls, "get_group_settings", side_effect=lambda chat_id: dict(state)), \
             patch.object(group_controls, "set_group_settings", side_effect=lambda chat_id, value: state.update(value)), \
             patch.object(group_controls, "log_action"):
            self.message["text"] = "قفل گروه"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertTrue(state["group_lock_previous_permissions"] == original)
            self.assertFalse(self.bot.permissions["can_send_messages"])
            self.assertFalse(self.bot.permissions["can_send_media_messages"])
            self.assertFalse(self.bot.permissions["can_send_link_message"])
            self.assertFalse(self.bot.permissions["can_send_forwarded_message"])
            self.assertFalse(self.bot.permissions["can_reply_to_story"])
            self.assertFalse(self.bot.permissions["can_add_story"])

            self.message["text"] = "وضعیت قفل گروه"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertIn("در حالت قفل", self.bot.sent[-1][1])

            self.message["text"] = "باز کردن گروه"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
            self.assertEqual(self.bot.permissions, original)
            self.assertNotIn("group_lock_previous_permissions", state)

    def test_non_admin_cannot_lock_group(self):
        with patch.object(group_controls, "is_group_admin", return_value=False):
            self.message["text"] = "قفل گروه"
            self.assertTrue(group_controls.handle_group_control_message(self.bot, self.message))
        self.assertIn("فقط برای مالک یا مدیر", self.bot.sent[-1][1])
        self.assertFalse(hasattr(self.bot, "permission_calls"))

