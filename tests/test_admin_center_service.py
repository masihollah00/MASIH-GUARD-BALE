import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database
from admin_center_service import (
    _backup, _restore, _audit_text, _settings_history_text, _groups_text, _bot_permissions_text, _group_security_assessment, _group_incidents_text, _group_moderation_report,
    handle_admin_center_message,
)


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 1}

    def get_me(self):
        return {"id": 999}

    def get_chat_member(self, chat_id, user_id):
        return {
            "status": "administrator", "can_delete_messages": True,
            "can_restrict_members": True, "can_pin_messages": False,
            "can_invite_users": True,
        }


class AdminCenterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch("database.DB_PATH", Path(self.temp.name) / "admin.sqlite3")
        self.db_patch.start()
        database.init_db()
        database.set_group_settings("-100", {"welcome_enabled": False, "custom_words": ["سلام"]})
        self.bot = FakeBot()

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def test_backup_restore_round_trip(self):
        backup = _backup("-100", "گروه آزمایشی")
        database.set_group_settings("-100", {"welcome_enabled": True})
        restored = _restore("-100", backup)
        self.assertEqual(restored, 2)
        self.assertEqual(database.get_group_settings("-100")["welcome_enabled"], False)

    def test_restore_rejects_backup_from_another_group(self):
        backup = _backup("-100", "Group")
        with self.assertRaises(ValueError):
            _restore("-200", backup)

    def test_audit_view_only_shows_matching_group_events(self):
        database.log_action(7, "group_backup_created", "chat_id=-100; command=backup")
        database.log_action(8, "group_backup_created", "chat_id=-200; command=backup")
        result = _audit_text("-100")
        self.assertIn("group_backup_created", result)
        self.assertNotIn("<code>8</code>", result)

    @patch("admin_center_service.is_group_admin", return_value=True)
    def test_group_admin_can_create_backup(self, _admin):
        message = {
            "chat": {"id": -100, "type": "supergroup", "title": "Test"},
            "from": {"id": 7}, "text": "پشتیبان گروه",
        }
        self.assertTrue(handle_admin_center_message(self.bot, message))
        self.assertTrue(self.bot.sent[0][1].startswith("MASIH_GUARD_BACKUP_V1"))

    @patch("admin_center_service.is_group_admin", return_value=False)
    def test_non_admin_cannot_create_backup(self, _admin):
        message = {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 7}, "text": "پشتیبان گروه",
        }
        self.assertTrue(handle_admin_center_message(self.bot, message))
        self.assertIn("فقط مدیر", self.bot.sent[0][1])

    @patch("admin_center_service.is_group_admin", return_value=True)
    def test_ai_admin_analysis_uses_aggregates_and_not_raw_chat_text(self, _admin):
        with database.connect() as db:
            db.execute("""CREATE TABLE mg_group_members(
                chat_id TEXT NOT NULL,user_id TEXT NOT NULL,first_name TEXT DEFAULT '',
                username TEXT DEFAULT '',last_seen TEXT NOT NULL,message_count INTEGER DEFAULT 0,
                PRIMARY KEY(chat_id,user_id))""")
            db.execute(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                ("-100", "7", "Member", "2026-12-07T00:00:00+00:00", 60),
            )
        message = {
            "chat": {"id": -100, "type": "supergroup", "title": "Test"},
            "from": {"id": 7}, "text": "تحلیل هوشمند گروه",
        }
        seen = []
        def callback(prompt):
            seen.append(prompt)
            return "AI_RESULT"
        self.assertTrue(handle_admin_center_message(self.bot, message, callback))
        self.assertIn("AI_RESULT", self.bot.sent[-1][1])
        self.assertIn("پیام‌های معتبر ثبت‌شده: 60", seen[0])
        self.assertIn("متن پیام‌های اعضا جمع‌آوری یا ارسال نشده", seen[0])

    def test_security_assessment_warns_when_critical_filters_are_disabled(self):
        database.set_group_settings("-100", {
            "moderation_filters": {"link": False, "phishing": False}
        })
        level, report = _group_security_assessment("-100")
        self.assertEqual(level, "نیازمند بازبینی")
        self.assertIn("محافظ‌های مهم خاموش:", report)
        self.assertIn("<b>2</b>", report)
        self.assertIn("لینک", report)
        self.assertIn("فیشینگ و سرقت حساب", report)
        self.assertIn("دوباره فعال کنید", report)

    def test_security_assessment_does_not_claim_incidents_when_protections_are_enabled(self):
        database.set_group_settings("-100", {
            "moderation_filters": {"link": True, "phishing": True, "scam": True}
        })
        level, report = _group_security_assessment("-100")
        self.assertEqual(level, "مناسب بر اساس تنظیمات ذخیره‌شده")
        self.assertIn("همه محافظ‌های مهم", report)
        self.assertNotIn("تخلف شناسایی شد", report)

    def test_moderation_report_aggregates_only_the_requested_group(self):
        with database.connect() as db:
            db.execute("""CREATE TABLE mg_moderation_events(
                id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
                user_id TEXT NOT NULL, rule TEXT NOT NULL, removed INTEGER NOT NULL,
                created_at TEXT NOT NULL)""")
            now = __import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()
            db.executemany(
                "INSERT INTO mg_moderation_events(chat_id,user_id,rule,removed,created_at) VALUES(?,?,?,?,?)",
                [('-100','7','link',1,now),('-100','7','phishing',0,now),('-200','8','scam',1,now)],
            )
        report = _group_moderation_report('-100')
        self.assertIn('رویدادهای شناسایی‌شده: <b>2</b>', report)
        self.assertIn('اعضای یکتای درگیر: <b>1</b>', report)
        self.assertIn('پیام‌های حذف‌شده: <b>1</b>', report)
        self.assertIn('نرخ حذف موفق: <b>50%</b>', report)
        self.assertIn('لینک', report)
        self.assertNotIn('کلاهبرداری', report)
        self.assertNotIn('این پیام محرمانه است', report)

    @patch('admin_center_service.is_group_admin', return_value=True)
    def test_group_admin_can_request_moderation_report(self, _admin):
        message = {'chat': {'id': -100, 'type': 'supergroup'},
                   'from': {'id': 7}, 'text': 'گزارش عملکرد محافظ‌ها'}
        self.assertTrue(handle_admin_center_message(self.bot, message))
        self.assertIn('گزارش عملکرد محافظ‌ها', self.bot.sent[-1][1])

    @patch('admin_center_service.is_group_admin', return_value=False)
    def test_non_admin_cannot_request_moderation_report(self, _admin):
        message = {'chat': {'id': -100, 'type': 'supergroup'},
                   'from': {'id': 7}, 'text': 'گزارش عملکرد محافظ‌ها'}
        self.assertTrue(handle_admin_center_message(self.bot, message))
        self.assertIn('مدیر تأییدشده', self.bot.sent[-1][1])
    def test_group_incident_report_is_scoped_to_the_current_group(self):
        database.log_action(
            "system", "system_incident",
            "reference=ABC123; component=moderation; chat_id=-100; type=RuntimeError",
        )
        database.log_action(
            "system", "system_incident",
            "reference=XYZ789; component=payments; chat_id=-200; type=ValueError",
        )
        report = _group_incidents_text("-100")
        self.assertIn("ABC123", report)
        self.assertIn("moderation", report)
        self.assertNotIn("XYZ789", report)
        self.assertNotIn("payments", report)

    @patch("admin_center_service.is_group_admin", return_value=True)
    def test_group_admin_can_request_group_incident_report(self, _admin):
        database.log_action(
            "system", "system_incident",
            "reference=ABC123; component=moderation; chat_id=-100; type=RuntimeError",
        )
        message = {
            "chat": {"id": -100, "type": "supergroup", "title": "Test"},
            "from": {"id": 7}, "text": "رخدادهای امنیتی گروه",
        }
        self.assertTrue(handle_admin_center_message(self.bot, message))
        self.assertIn("ABC123", self.bot.sent[-1][1])

    @patch("admin_center_service.is_group_admin", return_value=False)
    def test_non_admin_cannot_request_group_incident_report(self, _admin):
        message = {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 7}, "text": "رخدادهای امنیتی گروه",
        }
        self.assertTrue(handle_admin_center_message(self.bot, message))
        self.assertIn("مدیر تأییدشده", self.bot.sent[-1][1])

    def test_bot_permissions_report_uses_explicit_bale_fields(self):
        report = _bot_permissions_text(self.bot, "-100")
        self.assertIn("حذف پیام: مجاز", report)
        self.assertIn("سنجاق پیام: غیرفعال", report)
        self.assertIn("وضعیت ربات", report)

    @patch("admin_center_service.is_group_admin", return_value=True)
    def test_group_admin_can_request_bot_permission_report(self, _admin):
        message = {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 7}, "text": "بررسی مجوزهای ربات",
        }
        self.assertTrue(handle_admin_center_message(self.bot, message))
        self.assertIn("گزارش مجوزهای MASIH GUARD", self.bot.sent[0][1])

    @patch("admin_center_service.is_group_admin", return_value=True)
    def test_group_health_report_combines_permissions_and_real_activity(self, _admin):
        with database.connect() as db:
            db.execute("""CREATE TABLE mg_group_members(
                chat_id TEXT NOT NULL,user_id TEXT NOT NULL,first_name TEXT DEFAULT '',
                username TEXT DEFAULT '',last_seen TEXT NOT NULL,message_count INTEGER DEFAULT 0,
                PRIMARY KEY(chat_id,user_id))""")
            db.execute(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                ("-100", "7", "Member", "2026-12-07T00:00:00+00:00", 30),
            )
        message = {
            "chat": {"id": -100, "type": "supergroup", "title": "Test"},
            "from": {"id": 7}, "text": "سلامت گروه",
        }
        self.assertTrue(handle_admin_center_message(self.bot, message))
        report = self.bot.sent[-1][1]
        self.assertIn("ارزیابی سلامت گروه", report)
        self.assertIn("گزارش مجوزهای MASIH GUARD", report)
        self.assertIn("خلاصه مدیریتی گروه", report)
        self.assertIn("اعضای مشاهده‌شده", report)

    @patch("admin_center_service.is_group_admin", return_value=False)
    def test_non_admin_cannot_request_group_health_report(self, _admin):
        message = {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 7}, "text": "سلامت گروه",
        }
        self.assertTrue(handle_admin_center_message(self.bot, message))
        self.assertIn("مدیر تأییدشده", self.bot.sent[-1][1])

    def test_settings_history_is_scoped_to_the_current_group(self):
        database.log_action(7, "group_setting_changed",
                            "chat_id=-100; key=welcome_enabled; old=1; new=0")
        database.log_action(8, "group_setting_changed",
                            "chat_id=-200; key=weekly_challenge_enabled; old=1; new=0")
        report = _settings_history_text("-100")
        self.assertIn("خوشامدگویی", report)
        self.assertIn("روشن ← خاموش", report)
        self.assertIn("<code>7</code>", report)
        self.assertNotIn("<code>8</code>", report)

    @patch("admin_center_service.is_group_admin", return_value=True)
    def test_group_admin_can_open_settings_history(self, _admin):
        database.log_action(7, "group_setting_changed",
                            "chat_id=-100; key=welcome_enabled; old=1; new=0")
        message = {
            "chat": {"id": -100, "type": "supergroup", "title": "Test"},
            "from": {"id": 7}, "text": "تاریخچه تنظیمات گروه",
        }
        self.assertTrue(handle_admin_center_message(self.bot, message))
        self.assertIn("تاریخچه تغییرات تنظیمات گروه", self.bot.sent[-1][1])

    @patch("admin_center_service.OWNER_USERNAME", "masih_hack")
    def test_owner_can_open_multi_group_center(self):
        with database.connect() as db:
            db.execute(
                "UPDATE groups SET title=?,owner_id=? WHERE chat_id=?",
                ("Test Group", "7", "-100"),
            )
        message = {
            "chat": {"id": 7, "type": "private"},
            "from": {"id": 7, "username": "masih_Hack"},
            "text": "مرکز گروه‌ها",
        }
        self.assertTrue(handle_admin_center_message(self.bot, message))
        self.assertIn("Test Group", self.bot.sent[0][1])


if __name__ == "__main__":
    unittest.main()
