import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import topic_service


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 501}


class TopicServiceTests(unittest.TestCase):
    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(handle)
        self.bot = FakeBot()
        self.admin = {"id": 10, "first_name": "مدیر"}
        self.target = {"id": 20, "first_name": "عضو"}
        self.group = {"id": -100, "type": "supergroup"}

    def tearDown(self):
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass

    def _connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def _message(self, text, sender=None, reply=None, message_id=100, chat=None):
        value = {
            "chat": chat or self.group,
            "from": sender or self.admin,
            "text": text,
            "message_id": message_id,
        }
        if reply is not None:
            value["reply_to_message"] = reply
        return value

    def test_admin_sets_topic_and_every_target_message_gets_reply(self):
        reply = {"message_id": 90, "from": self.target}
        with patch.object(topic_service, "connect", side_effect=self._connect), \
             patch.object(topic_service, "is_group_admin", return_value=True):
            command = self._message("تنظیم سوژه ستاره گروه", reply=reply)
            self.assertTrue(topic_service.handle_topic_message(self.bot, command))
            self.assertIn("ستاره گروه", self.bot.sent[-1][1])

            target_message = self._message("سلام به همه", sender=self.target, message_id=101)
            self.assertFalse(topic_service.handle_topic_message(self.bot, target_message))

        chat_id, text, kwargs = self.bot.sent[-1]
        self.assertEqual(chat_id, -100)
        self.assertIn("ستاره گروه", text)
        self.assertEqual(kwargs["reply_to_message_id"], 101)
        self.assertEqual(kwargs["parse_mode"], "HTML")

    def test_topic_is_scoped_to_group(self):
        reply = {"message_id": 90, "from": self.target}
        other_group = {"id": -200, "type": "supergroup"}
        with patch.object(topic_service, "connect", side_effect=self._connect), \
             patch.object(topic_service, "is_group_admin", return_value=True):
            self.assertTrue(topic_service.handle_topic_message(
                self.bot, self._message("تنظیم سوژه مهمان ویژه", reply=reply)))
            self.assertFalse(topic_service.handle_topic_message(
                self.bot, self._message("پیام در گروه دیگر", sender=self.target, chat=other_group)))
        self.assertEqual(len(self.bot.sent), 1)

    def test_admin_can_remove_existing_topic(self):
        reply = {"message_id": 90, "from": self.target}
        with patch.object(topic_service, "connect", side_effect=self._connect), \
             patch.object(topic_service, "is_group_admin", return_value=True):
            topic_service.handle_topic_message(self.bot, self._message("تنظیم سوژه عضو ویژه", reply=reply))
            self.assertTrue(topic_service.handle_topic_message(
                self.bot, self._message("حذف سوژه", reply=reply, message_id=102)))
            self.assertIn("حذف شد", self.bot.sent[-1][1])
            before = len(self.bot.sent)
            topic_service.handle_topic_message(
                self.bot, self._message("پیام بعدی", sender=self.target, message_id=103))
            self.assertEqual(len(self.bot.sent), before)

    def test_non_admin_cannot_set_topic(self):
        reply = {"message_id": 90, "from": self.target}
        with patch.object(topic_service, "is_group_admin", return_value=False):
            self.assertTrue(topic_service.handle_topic_message(
                self.bot, self._message("تنظیم سوژه ستاره", reply=reply)))
        self.assertIn("فقط برای مدیران", self.bot.sent[-1][1])

    def test_command_requires_reply_and_cannot_target_self(self):
        with patch.object(topic_service, "is_group_admin", return_value=True):
            self.assertTrue(topic_service.handle_topic_message(
                self.bot, self._message("تنظیم سوژه ستاره")))
            self.assertIn("ریپلای", self.bot.sent[-1][1])
            self.assertTrue(topic_service.handle_topic_message(
                self.bot, self._message("تنظیم سوژه ستاره", reply={"from": self.admin})))
            self.assertIn("خودت", self.bot.sent[-1][1])

    def test_label_is_plain_text_and_limited_to_40_characters(self):
        reply = {"message_id": 90, "from": self.target}
        with patch.object(topic_service, "connect", side_effect=self._connect), \
             patch.object(topic_service, "is_group_admin", return_value=True):
            self.assertTrue(topic_service.handle_topic_message(
                self.bot, self._message("تنظیم سوژه <b>bad</b>", reply=reply)))
            self.assertIn("متن ساده", self.bot.sent[-1][1])
            self.assertTrue(topic_service.handle_topic_message(
                self.bot, self._message("تنظیم سوژه " + "الف" * 41, reply=reply)))
            self.assertIn("۴۰", self.bot.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
