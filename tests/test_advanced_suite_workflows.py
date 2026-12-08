import os
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch

import advanced_suite_service as suite
import group_tools_service as group_tools


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, body, **kwargs):
        self.sent.append((chat_id, body, kwargs))


class AdvancedSuiteWorkflowTests(unittest.TestCase):
    def test_crisis_mode_enables_and_restores_filter_settings(self):
        chat = {"id": "-100123", "type": "supergroup", "title": "Test"}
        message = {"chat": chat, "from": {"id": 7}}
        settings = {
            "strict_moderation_mode": False,
            "moderation_extra_filters": {"flood": False, "commands": False},
        }
        bot = FakeBot()
        with patch.object(suite, "_need_admin", return_value=chat), \
             patch.object(suite, "_settings", return_value=settings), \
             patch.object(suite, "_set_settings", side_effect=lambda _cid, value: (lambda saved: (settings.clear(), settings.update(saved)))(dict(value))), \
             patch.object(suite, "_audit"), \
             patch.object(suite, "_send", side_effect=lambda b, cid, body: b.send_message(cid, body)):
            suite._group_command(bot, message, "بحران روشن")
            self.assertTrue(settings["mgx_incident_mode"])
            self.assertTrue(settings["strict_moderation_mode"])
            self.assertTrue(settings["moderation_extra_filters"]["flood"])
            self.assertTrue(settings["moderation_extra_filters"]["commands"])
            suite._group_command(bot, message, "بحران خاموش")
            self.assertFalse(settings["mgx_incident_mode"])
            self.assertFalse(settings["strict_moderation_mode"])
            self.assertEqual(settings["moderation_extra_filters"], {"flood": False, "commands": False})
            settings["strict_moderation_mode"] = True
            suite._group_command(bot, message, "بحران خاموش")
            self.assertTrue(settings["strict_moderation_mode"])
            self.assertFalse(settings["mgx_incident_mode"])

    def test_each_unique_moderated_message_counts_once_for_levels(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = os.path.join(folder, "members.sqlite3")

            @contextmanager
            def connect():
                db = sqlite3.connect(db_path)
                db.row_factory = sqlite3.Row
                try:
                    yield db
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
                finally:
                    db.close()

            with connect() as db:
                db.execute("""CREATE TABLE mg_group_members(
                    chat_id TEXT NOT NULL,user_id TEXT NOT NULL,first_name TEXT NOT NULL DEFAULT '',
                    username TEXT NOT NULL DEFAULT '',joined_at TEXT,last_seen TEXT NOT NULL,
                    message_count INTEGER NOT NULL DEFAULT 0,last_xp_at TEXT,
                    PRIMARY KEY(chat_id,user_id))""")
            message = {
                "chat": {"id": -100123, "type": "supergroup"},
                "from": {"id": 55, "first_name": "Member"},
                "message_id": 1,
            }
            previous_ensure = group_tools._ensure
            try:
                with patch.object(group_tools, "_ensure"), \
                     patch.object(group_tools, "connect", side_effect=connect), \
                     patch.object(group_tools, "get_group_settings", return_value={}), \
                     patch.object(group_tools, "_record_daily_missions", return_value=(0, [])), \
                     patch.object(group_tools, "record_message_event", side_effect=[True, False, True]):
                    group_tools.record_group_activity(FakeBot(), message)
                    group_tools.record_group_activity(FakeBot(), message)
                    message["message_id"] = 2
                    group_tools.record_group_activity(FakeBot(), message)
                with connect() as db:
                    count = db.execute("SELECT message_count FROM mg_group_members WHERE chat_id='-100123' AND user_id='55'").fetchone()[0]
                self.assertEqual(count, 2)
            finally:
                group_tools._ensure = previous_ensure

    def test_ticket_body_is_saved_and_open_ticket_limit_is_enforced(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = os.path.join(folder, "test.sqlite3")

            @contextmanager
            def connect():
                db = sqlite3.connect(db_path)
                db.row_factory = sqlite3.Row
                try:
                    yield db
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
                finally:
                    db.close()

            bot = FakeBot()
            previous_ready = suite._READY
            suite._READY = False
            try:
                with patch.object(suite, "connect", side_effect=connect), \
                     patch.object(suite, "OWNER_ID", None), \
                     patch.object(suite, "_send", side_effect=lambda b, cid, body: b.send_message(cid, body)):
                    self.assertTrue(suite._dispatch_ticket(bot, 22, 99, "تیکت مشکل ورود | توضیحات کامل"))
                    with connect() as db:
                        row = db.execute("SELECT subject,body,status FROM mgx_tickets").fetchone()
                    self.assertEqual(row["subject"], "مشکل ورود")
                    self.assertEqual(row["body"], "توضیحات کامل")
                    self.assertEqual(row["status"], "open")

                    suite._dispatch_ticket(bot, 22, 99, "تیکت دوم")
                    suite._dispatch_ticket(bot, 22, 99, "تیکت سوم")
                    suite._dispatch_ticket(bot, 22, 99, "تیکت چهارم")
                    with connect() as db:
                        count = db.execute("SELECT COUNT(*) FROM mgx_tickets WHERE user_id='99' AND status='open'").fetchone()[0]
                    self.assertEqual(count, 3)
                    self.assertTrue(any("حداکثر ۳ تیکت باز" in body for _, body, _ in bot.sent))
            finally:
                suite._READY = previous_ready


if __name__ == "__main__":
    unittest.main()
