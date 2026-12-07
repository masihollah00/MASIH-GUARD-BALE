import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import database
import operations_intelligence_service as ops


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 1}


class OperationsIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch("database.DB_PATH", Path(self.temp.name) / "ops.sqlite3")
        self.db_patch.start()
        ops._READY = False
        database.init_db()
        with database.connect() as db:
            db.executescript("""
            CREATE TABLE mg_group_warnings(
                id INTEGER PRIMARY KEY AUTOINCREMENT,chat_id TEXT,user_id TEXT,
                actor_id TEXT,reason TEXT,created_at TEXT,active INTEGER DEFAULT 1);
            CREATE TABLE mg_group_appeals(
                id INTEGER PRIMARY KEY AUTOINCREMENT,chat_id TEXT,warning_id INTEGER,
                user_id TEXT,body TEXT,created_at TEXT,status TEXT DEFAULT 'open',
                reviewed_by TEXT DEFAULT '',reviewed_at TEXT);
            CREATE TABLE mg_group_cases(
                id INTEGER PRIMARY KEY AUTOINCREMENT,chat_id TEXT,actor_id TEXT,
                body TEXT,status TEXT DEFAULT 'open',created_at TEXT);
            CREATE TABLE mg_group_rules(
                id INTEGER PRIMARY KEY AUTOINCREMENT,chat_id TEXT,trigger_text TEXT,
                response_text TEXT,enabled INTEGER DEFAULT 1,created_by TEXT,created_at TEXT);
            CREATE TABLE mg_group_schedules(
                id INTEGER PRIMARY KEY AUTOINCREMENT,chat_id TEXT,creator_id TEXT,
                body TEXT,due_at TEXT,status TEXT DEFAULT 'pending',created_at TEXT);
            CREATE TABLE mg_group_faq(
                id INTEGER PRIMARY KEY AUTOINCREMENT,chat_id TEXT,question TEXT,
                answer TEXT,created_by TEXT,created_at TEXT);
            CREATE TABLE mgp_automations(
                id INTEGER PRIMARY KEY AUTOINCREMENT,chat_id TEXT,trigger_text TEXT,
                response_text TEXT,enabled INTEGER DEFAULT 1,created_by TEXT,created_at TEXT);
            """)
        ops._ensure()
        self.bot = FakeBot()
        self.message = {
            "chat": {"id": -100, "type": "supergroup", "title": "Ops"},
            "from": {"id": 7, "first_name": "Admin"},
            "text": "",
        }

    def tearDown(self):
        ops._READY = False
        self.db_patch.stop()
        self.temp.cleanup()

    @patch("operations_intelligence_service.is_group_admin", return_value=True)
    def test_period_report_uses_group_scoped_events(self, _admin):
        now = datetime.now(timezone.utc)
        with database.connect() as db:
            db.execute(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,joined_at,last_seen,message_count) VALUES(?,?,?,?,?,?)",
                ("-100", "7", "Admin", (now-timedelta(hours=2)).isoformat(), now.isoformat(), 2),
            )
            db.execute(
                "INSERT INTO mg_group_message_events(chat_id,message_id,user_id,event_at) VALUES(?,?,?,?)",
                ("-100", "m1", "7", (now-timedelta(hours=1)).isoformat()),
            )
        self.assertTrue(ops.handle_message(self.bot, dict(self.message, text="گزارش ۲۴ ساعته")))
        self.assertIn("پیام‌های ثبت‌شده: <b>1</b>", self.bot.sent[-1][1])
        self.assertIn("ورودهای ثبت‌شده: <b>1</b>", self.bot.sent[-1][1])

    @patch("operations_intelligence_service.is_group_admin", return_value=True)
    def test_appeal_sla_and_stale_appeal_reports(self, _admin):
        now = datetime.now(timezone.utc)
        with database.connect() as db:
            db.execute(
                "INSERT INTO mg_group_appeals(chat_id,user_id,body,created_at,status,reviewed_at) VALUES(?,?,?,?,?,?)",
                ("-100", "8", "appeal", (now-timedelta(hours=5)).isoformat(), "closed", now.isoformat()),
            )
            db.execute(
                "INSERT INTO mg_group_appeals(chat_id,user_id,body,created_at,status) VALUES(?,?,?,?,?)",
                ("-100", "9", "pending", (now-timedelta(hours=60)).isoformat(), "open"),
            )
        self.assertTrue(ops.handle_message(self.bot, dict(self.message, text="میانگین رسیدگی اعتراض")))
        self.assertIn("5.0 ساعت", self.bot.sent[-1][1])
        self.assertTrue(ops.handle_message(self.bot, dict(self.message, text="اعتراض‌های معطل")))
        self.assertIn("کاربر <code>9</code>", self.bot.sent[-1][1])

    @patch("operations_intelligence_service.is_group_admin", return_value=False)
    def test_non_admin_is_denied(self, _admin):
        self.assertTrue(ops.handle_message(self.bot, dict(self.message, text="وضعیت یکپارچه گروه")))
        self.assertIn("فقط برای مدیران", self.bot.sent[-1][1])

    @patch("operations_intelligence_service.is_group_admin", return_value=True)
    def test_weekday_and_automation_reports(self, _admin):
        now = datetime.now(timezone.utc)
        with database.connect() as db:
            db.execute(
                "INSERT INTO mg_group_message_events(chat_id,message_id,user_id,event_at) VALUES(?,?,?,?)",
                ("-100", "day1", "7", now.isoformat()),
            )
            db.execute(
                "INSERT INTO mg_group_rules(chat_id,trigger_text,response_text,enabled,created_by,created_at) VALUES(?,?,?,?,?,?)",
                ("-100", "hello", "hi", 1, "7", now.isoformat()),
            )
        self.assertTrue(ops.handle_message(self.bot, dict(self.message, text="توزیع روزهای هفته")))
        self.assertIn("دوشنبه", self.bot.sent[-1][1])
        self.assertTrue(ops.handle_message(self.bot, dict(self.message, text="وضعیت اتوماسیون‌ها")))
        self.assertIn("فعال: <b>1</b>", self.bot.sent[-1][1])

    @patch("operations_intelligence_service.is_group_admin", return_value=True)
    def test_twenty_command_help_is_available(self, _admin):
        self.assertTrue(ops.handle_message(self.bot, dict(self.message, text="مرکز عملیات")))
        self.assertIn("میانگین رسیدگی اعتراض", self.bot.sent[-1][1])
        self.assertIn("وضعیت یکپارچه گروه", self.bot.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
