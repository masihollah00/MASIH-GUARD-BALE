import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import database
from premium_operations_service import handle_premium_operations_message


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 1}


class PremiumOperationsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch("database.DB_PATH", Path(self.temp.name) / "test.sqlite3")
        self.db_patch.start()
        database.init_db()
        with database.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS mg_group_members(
                chat_id TEXT NOT NULL,user_id TEXT NOT NULL,first_name TEXT DEFAULT '',
                username TEXT DEFAULT '',joined_at TEXT,last_seen TEXT NOT NULL,
                message_count INTEGER NOT NULL DEFAULT 0,last_xp_at TEXT,
                PRIMARY KEY(chat_id,user_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS mg_group_message_events(
                chat_id TEXT NOT NULL,message_id TEXT NOT NULL,user_id TEXT NOT NULL DEFAULT '',
                event_at TEXT NOT NULL,PRIMARY KEY(chat_id,message_id))""")
        self.bot = FakeBot()
        self.group = {"chat": {"id": -100, "type": "supergroup", "title": "Test"}, "from": {"id": 7}}

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def test_monthly_league_uses_only_current_group_events(self):
        stamp = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        with database.connect() as db:
            db.execute("INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen) VALUES(?,?,?,?)",
                       ("-100", "7", "Member", stamp))
            db.execute("INSERT INTO mg_group_message_events(chat_id,message_id,user_id,event_at) VALUES(?,?,?,?)",
                       ("-100", "1", "7", stamp))
            db.execute("INSERT INTO mg_group_message_events(chat_id,message_id,user_id,event_at) VALUES(?,?,?,?)",
                       ("-100", "2", "7", stamp))
            db.execute("INSERT INTO mg_group_message_events(chat_id,message_id,user_id,event_at) VALUES(?,?,?,?)",
                       ("-200", "3", "8", stamp))
        self.assertTrue(handle_premium_operations_message(self.bot, dict(self.group, text="لیگ ماهانه")))
        self.assertIn("Member", self.bot.sent[-1][1])
        self.assertIn("2", self.bot.sent[-1][1])
        self.assertNotIn("8", self.bot.sent[-1][1])

    @patch("premium_operations_service.is_group_admin", return_value=True)
    def test_security_preset_persists_filters_and_extra_controls(self, _admin):
        self.assertTrue(handle_premium_operations_message(
            self.bot, dict(self.group, text="قالب امنیتی سختگیرانه")))
        settings = database.get_group_settings(-100)
        self.assertTrue(settings["moderation_filters"]["link"])
        self.assertTrue(settings["moderation_extra_filters"]["flood"])
        self.assertTrue(settings["moderation_extra_filters"]["commands"])
        self.assertTrue(settings["strict_moderation_mode"])

    @patch("premium_operations_service.is_group_admin", return_value=False)
    def test_non_admin_cannot_change_security_preset(self, _admin):
        self.assertTrue(handle_premium_operations_message(
            self.bot, dict(self.group, text="قالب امنیتی دوستانه")))
        self.assertIn("فقط برای مدیر", self.bot.sent[-1][1])
        self.assertEqual(database.get_group_settings(-100), {})

    @patch("premium_operations_service._is_owner", return_value=True)
    def test_owner_health_command_does_not_expose_secrets(self, _owner):
        message = {"chat": {"id": 7, "type": "private"}, "from": {"id": 7}, "text": "سلامت ربات"}
        self.assertTrue(handle_premium_operations_message(self.bot, message))
        report = self.bot.sent[-1][1]
        self.assertIn("گزارش سلامت", report)
        self.assertNotIn("TOKEN", report)
        self.assertNotIn("BALE_BOT_TOKEN", report)


if __name__ == "__main__":
    unittest.main()
