import os
import tempfile
import unittest
from unittest.mock import patch


class OriginRegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        from pathlib import Path
        import config
        self.old_path = config.DB_PATH
        config.DB_PATH = Path(self.tmp.name) / "test.sqlite3"
        import database
        database.DB_PATH = config.DB_PATH
        from origin_registry import init_origin_registry
        init_origin_registry()

    def tearDown(self):
        import config, database
        config.DB_PATH = self.old_path
        database.DB_PATH = self.old_path
        self.tmp.cleanup()

    class Bot:
        def __init__(self):
            self.sent = []
        def send_message(self, chat_id, text, **kwargs):
            self.sent.append((chat_id, text, kwargs))

    def test_admin_registers_and_member_retrieves_origin_by_reply(self):
        from origin_registry import handle_origin_message
        bot = self.Bot()
        original = {"message_id": 11, "from": {"id": 42, "first_name": "احسان"}, "text": "احسان ۲۰ خوزستان"}
        register = {"chat": {"id": -100, "type": "supergroup"}, "from": {"id": 7}, "text": "ثبت اصل", "reply_to_message": original}
        self.assertTrue(handle_origin_message(bot, register, lambda *_: True))
        retrieve = {"chat": {"id": -100, "type": "supergroup"}, "from": {"id": 8}, "text": "اصل", "reply_to_message": {"from": {"id": 42, "first_name": "احسان"}}}
        self.assertTrue(handle_origin_message(bot, retrieve, lambda *_: False))
        self.assertIn("احسان ۲۰ خوزستان", bot.sent[-1][1])
        self.assertIn("ثبت فعال", bot.sent[-1][1])

    def test_non_admin_cannot_register_and_other_groups_are_isolated(self):
        from origin_registry import handle_origin_message
        bot = self.Bot()
        original = {"message_id": 11, "from": {"id": 42}, "text": "مریم ۲۰ خوزستان"}
        register = {"chat": {"id": -100, "type": "group"}, "from": {"id": 7}, "text": "ثبت اصل", "reply_to_message": original}
        handle_origin_message(bot, register, lambda *_: False)
        self.assertIn("فقط برای مدیران", bot.sent[-1][1])
        retrieve = {"chat": {"id": -200, "type": "group"}, "from": {"id": 8}, "text": "اصل", "reply_to_message": {"from": {"id": 42}}}
        handle_origin_message(bot, retrieve, lambda *_: False)
        self.assertIn("هنوز اصلی", bot.sent[-1][1])
