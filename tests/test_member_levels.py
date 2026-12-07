import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database
from group_tools_service import (
    _level_snapshot, _level_text, _level_leaderboard, _stats,
    record_group_activity, handle_group_tools_message,
)


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 1}


class MemberLevelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch("database.DB_PATH", Path(self.temp.name) / "levels.sqlite3")
        self.db_patch.start()
        database.init_db()
        with database.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS mg_group_members(
                chat_id TEXT NOT NULL, user_id TEXT NOT NULL,
                first_name TEXT NOT NULL DEFAULT '', username TEXT NOT NULL DEFAULT '',
                joined_at TEXT, last_seen TEXT NOT NULL,
                message_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(chat_id,user_id))""")
        self.bot = FakeBot()

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def test_one_level_per_thirty_messages_and_progress_rollover(self):
        with database.connect() as db:
            db.execute(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                ("-100", "7", "Member", "2026-12-07T00:00:00+00:00", 65),
            )
        info = _level_snapshot("-100", "7")
        self.assertEqual(info["level"], 2)
        self.assertEqual(info["progress"], 5)
        self.assertEqual(info["count"], 65)
        self.assertIn("۲۵", _level_text("-100", "7").translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")))

    def test_leaderboard_orders_members_by_message_count(self):
        with database.connect() as db:
            db.executemany(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                [
                    ("-100", "1", "First", "2026-12-07T00:00:00+00:00", 30),
                    ("-100", "2", "Second", "2026-12-07T00:00:00+00:00", 90),
                ],
            )
        result = _level_leaderboard("-100")
        self.assertLess(result.index("Second"), result.index("First"))
        self.assertIn("لِول <b>3</b>", result)
        self.assertIn("90 پیام", result)

    @patch("group_tools_service._top_chatters", return_value=[
        {"name": "Top Member", "messages": 42}
    ])
    @patch("group_tools_service._report_metrics", side_effect=[
        (10, 2, [0] * 24), (70, 5, [0] * 24), (210, 8, [0] * 24)
    ])
    def test_group_dashboard_includes_daily_weekly_monthly_stats_and_ranking(self, _metrics, _top):
        with database.connect() as db:
            db.execute(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                ("-100", "7", "Member", "2026-12-07T00:00:00+00:00", 90),
            )
        report = _stats("-100")
        self.assertIn("۲۴ ساعت اخیر", report.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")))
        self.assertIn("۷ روز اخیر", report.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")))
        self.assertIn("۳۰ روز اخیر", report.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")))
        self.assertIn("Top Member", report)
        self.assertIn("42", report)

    def test_duplicate_delivery_is_ignored_but_distinct_messages_count(self):
        message = {
            "chat": {"id": -100, "type": "supergroup", "title": "Test"},
            "from": {"id": 7, "first_name": "Member", "is_bot": False},
            "message_id": 88,
            "date": 1796600000,
            "text": "سلام به همه",
        }
        record_group_activity(self.bot, message)
        record_group_activity(self.bot, message)
        rapid_copy = dict(message, message_id=89)
        record_group_activity(self.bot, rapid_copy)
        with database.connect() as db:
            row = db.execute(
                "SELECT message_count FROM mg_group_members WHERE chat_id='-100' AND user_id='7'"
            ).fetchone()
        self.assertEqual(row["message_count"], 2)

    def test_activity_leaderboard_command_is_available_to_regular_members(self):
        with database.connect() as db:
            db.execute(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                ("-100", "7", "Member", "2026-12-07T00:00:00+00:00", 30),
            )
        message = {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 7, "first_name": "Member"},
            "text": "جدول فعالیت",
        }
        with patch("group_tools_service.is_group_admin", return_value=False):
            self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertIn("برترین اعضای فعال", self.bot.sent[0][1])

    def test_short_level_aliases_are_available_to_regular_members(self):
        for command in ("لول", "سطح"):
            message = {
                "chat": {"id": -100, "type": "supergroup"},
                "from": {"id": 7, "first_name": "Member"},
                "text": command,
            }
            with patch("group_tools_service.is_group_admin", return_value=False):
                self.assertTrue(handle_group_tools_message(self.bot, message))
            self.assertIn("پروفایل فعالیت شما", self.bot.sent[-1][1])

    def test_level_command_is_available_to_regular_members(self):
        message = {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 7, "first_name": "Member"},
            "text": "لول من",
        }
        with patch("group_tools_service.is_group_admin", return_value=False):
            self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertIn("پروفایل فعالیت شما", self.bot.sent[0][1])


if __name__ == "__main__":
    unittest.main()
