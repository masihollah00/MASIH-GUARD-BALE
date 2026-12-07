import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import database
import advanced_analytics_service as analytics


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 1}


class AdvancedAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch("database.DB_PATH", Path(self.temp.name) / "analytics.sqlite3")
        self.patch.start()
        analytics._READY = False
        database.init_db()
        with database.connect() as db:
            db.executescript("""
            CREATE TABLE mg_group_members(
                chat_id TEXT NOT NULL,user_id TEXT NOT NULL,first_name TEXT DEFAULT '',
                username TEXT DEFAULT '',joined_at TEXT,last_seen TEXT NOT NULL,
                message_count INTEGER NOT NULL DEFAULT 0,last_xp_at TEXT,
                PRIMARY KEY(chat_id,user_id));
            CREATE TABLE mg_group_message_events(
                chat_id TEXT NOT NULL,message_id TEXT NOT NULL,user_id TEXT NOT NULL DEFAULT '',
                event_at TEXT NOT NULL,PRIMARY KEY(chat_id,message_id));
            """)
        analytics._ensure()
        self.bot = FakeBot()
        self.message = {
            "chat": {"id": -100, "type": "supergroup", "title": "Analytics test"},
            "from": {"id": 7, "first_name": "Admin"},
            "text": "",
        }

    def tearDown(self):
        analytics._READY = False
        self.patch.stop()
        self.temp.cleanup()

    @patch("advanced_analytics_service.is_group_admin", return_value=True)
    def test_group_analysis_uses_real_message_events(self, _admin):
        now = datetime.now(timezone.utc)
        with database.connect() as db:
            db.execute(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                ("-100", "7", "Admin", now.isoformat(), 3),
            )
            for n in range(3):
                db.execute(
                    "INSERT INTO mg_group_message_events(chat_id,message_id,user_id,event_at) VALUES(?,?,?,?)",
                    ("-100", str(n), "7", (now-timedelta(hours=n)).isoformat()),
                )
        self.assertTrue(analytics.handle_message(self.bot, dict(self.message, text="تحلیل هوشمند گروه")))
        self.assertIn("پیام‌های ۷ روز اخیر: <b>3</b>", self.bot.sent[-1][1])
        self.assertIn("ساعات پرترافیک", self.bot.sent[-1][1])

    @patch("advanced_analytics_service.is_group_admin", return_value=True)
    def test_member_analysis_by_reply(self, _admin):
        now = datetime.now(timezone.utc)
        with database.connect() as db:
            db.execute(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                ("-100", "8", "Member", now.isoformat(), 4),
            )
            db.execute(
                "INSERT INTO mg_group_message_events(chat_id,message_id,user_id,event_at) VALUES(?,?,?,?)",
                ("-100", "m1", "8", now.isoformat()),
            )
        msg = dict(self.message, text="تحلیل عضو", reply_to_message={"from": {"id": 8}})
        self.assertTrue(analytics.handle_message(self.bot, msg))
        self.assertIn("Member", self.bot.sent[-1][1])
        self.assertIn("پیام ثبت‌شده در ۷ روز: <b>1</b>", self.bot.sent[-1][1])

    @patch("advanced_analytics_service.is_group_admin", return_value=False)
    def test_non_admin_cannot_read_analytics_or_write_notes(self, _admin):
        self.assertTrue(analytics.handle_message(self.bot, dict(self.message, text="تحلیل هوشمند گروه")))
        self.assertIn("فقط برای مدیران", self.bot.sent[-1][1])
        self.assertTrue(analytics.handle_message(self.bot, dict(self.message, text="یادداشت مدیریتی test note")))
        self.assertIn("فقط مدیران", self.bot.sent[-1][1])

    @patch("advanced_analytics_service.is_group_admin", return_value=True)
    def test_admin_notes_are_persisted_and_listed(self, _admin):
        self.assertTrue(analytics.handle_message(self.bot, dict(self.message, text="یادداشت مدیریتی پیگیری تنظیمات امنیتی")))
        self.assertIn("ثبت شد", self.bot.sent[-1][1])
        self.assertTrue(analytics.handle_message(self.bot, dict(self.message, text="یادداشت‌های مدیریتی")))
        self.assertIn("پیگیری تنظیمات امنیتی", self.bot.sent[-1][1])

    @patch("advanced_analytics_service.is_group_admin", return_value=True)
    def test_low_activity_report_is_bounded(self, _admin):
        old = (datetime.now(timezone.utc)-timedelta(days=20)).isoformat()
        with database.connect() as db:
            db.execute(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                ("-100", "9", "Inactive", old, 2),
            )
        self.assertTrue(analytics.handle_message(self.bot, dict(self.message, text="اعضای کم‌فعال")))
        self.assertIn("Inactive", self.bot.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
