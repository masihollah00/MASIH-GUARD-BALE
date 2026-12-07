import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database
import advanced_platform_service as platform


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 1}


class AdvancedPlatformTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch("database.DB_PATH", Path(self.temp.name) / "platform.sqlite3")
        self.patch.start()
        platform._READY = False
        database.init_db()
        platform._ensure()
        self.bot = FakeBot()
        self.message = {
            "chat": {"id": -100, "type": "supergroup", "title": "Test"},
            "from": {"id": 7, "first_name": "Admin"},
            "text": "",
        }
        with database.connect() as db:
            db.execute(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                ("-100", "7", "Admin", "2026-12-07T10:00:00+00:00", 60),
            )

    def tearDown(self):
        platform._READY = False
        self.patch.stop()
        self.temp.cleanup()

    @patch("advanced_platform_service.is_group_admin", return_value=True)
    def test_member_profile_and_group_league(self, _admin):
        self.assertTrue(platform.handle_message(self.bot, dict(self.message, text="پرونده من")))
        self.assertIn("سطح فعالیت: <b>2</b>", self.bot.sent[-1][1])
        self.assertTrue(platform.handle_message(self.bot, dict(self.message, text="لیگ گروهی")))
        self.assertIn("لیگ فعالیت", self.bot.sent[-1][1])

    @patch("advanced_platform_service.is_group_admin", return_value=True)
    def test_two_person_approval_requires_different_admin(self, _admin):
        self.assertTrue(platform.handle_message(self.bot, dict(self.message, text="تأیید دومرحله‌ای تغییر تنظیم حساس")))
        self.assertIn("درخواست تأیید دومرحله‌ای", self.bot.sent[-1][1])
        same_admin = dict(self.message, text="تأیید مرحله دوم 1")
        self.assertTrue(platform.handle_message(self.bot, same_admin))
        self.assertIn("مدیر دیگری", self.bot.sent[-1][1])
        other_admin = dict(self.message, from_={"id": 8})
        other_admin["from"] = {"id": 8}
        other_admin["text"] = "تأیید مرحله دوم 1"
        self.assertTrue(platform.handle_message(self.bot, other_admin))
        self.assertIn("تأیید مدیر دوم", self.bot.sent[-1][1])

    @patch("advanced_platform_service.is_group_admin", return_value=True)
    def test_group_settings_snapshot_can_be_restored(self, _admin):
        database.set_group_settings(-100, {"welcome_text": "before"})
        self.assertTrue(platform.handle_message(self.bot, dict(self.message, text="پشتیبان گروه")))
        database.set_group_settings(-100, {"welcome_text": "after"})
        self.assertTrue(platform.handle_message(self.bot, dict(self.message, text="بازیابی پشتیبان گروه 1")))
        self.assertEqual(database.get_group_settings(-100)["welcome_text"], "before")

    @patch("advanced_platform_service.is_group_admin", return_value=True)
    def test_exact_automation_and_removal(self, _admin):
        self.assertTrue(platform.handle_message(self.bot, dict(self.message, text="قانون پیام سلام مدیر | خوش آمدی")))
        self.assertTrue(platform.handle_message(self.bot, dict(self.message, text="سلام مدیر")))
        self.assertIn("خوش آمدی", self.bot.sent[-1][1])
        self.assertTrue(platform.handle_message(self.bot, dict(self.message, text="حذف قانون پیام 1")))

    @patch("advanced_platform_service.is_group_admin", return_value=False)
    def test_non_admin_cannot_create_mission(self, _admin):
        self.assertTrue(platform.handle_message(self.bot, dict(self.message, text="مأموریت جدید مشارکت | 100 | 24")))
        self.assertIn("فقط برای مدیر", self.bot.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
