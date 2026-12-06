import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database
from admin_center_service import (
    _backup, _restore, _audit_text, _groups_text,
    handle_admin_center_message,
)


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 1}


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

    @patch("admin_center_service.OWNER_USERNAME", "masih_hack")
    def test_owner_can_open_multi_group_center(self):
        with database.connect() as db:
            db.execute(
                "INSERT INTO groups(chat_id,title,owner_id,settings_json,created_at) VALUES(?,?,?,?,?)",
                ("-100", "Test Group", "7", "{}", "2026-12-07T00:00:00+00:00"),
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
