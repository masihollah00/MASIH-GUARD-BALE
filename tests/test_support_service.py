import os
import tempfile
import unittest
from unittest.mock import patch

import support_service


class FakeBot:
    def __init__(self):
        self.sent = []
        self.answered = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((str(chat_id), text, kwargs))
        return {"message_id": len(self.sent)}

    def answer_callback(self, callback_id, *args, **kwargs):
        self.answered.append(callback_id)


class SupportServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "support.sqlite3")
        self.path_patch = patch.object(support_service, "DB_PATH", self.db_path)
        self.path_patch.start()
        self.owner_patch = patch.object(support_service, "OWNER_ID", 9001)
        self.owner_patch.start()
        support_service.init_support()
        self.bot = FakeBot()

    def tearDown(self):
        self.owner_patch.stop()
        self.path_patch.stop()
        self.tmp.cleanup()

    def test_support_panel_discloses_prices_and_manual_activation(self):
        body, keyboard = support_service.support_panel()
        self.assertIn("۳۰٬۰۰۰ تومان", body)
        self.assertIn("۶۰٬۰۰۰ تومان", body)
        self.assertIn("۹۰٬۰۰۰ تومان", body)
        self.assertIn("به‌صورت دستی", body)
        self.assertIn("@ma3ih_coder", body)
        support_buttons = [button for row in keyboard["inline_keyboard"] for button in row if button.get("text") == "👨‍💻 ارتباط مستقیم با پشتیبانی"]
        self.assertEqual(len(support_buttons), 1)
        self.assertEqual(support_buttons[0]["url"], "https://ble.ir/ma3ih_coder")
        self.assertTrue(any(
            button.get("callback_data") == "sp:new:vip"
            for row in keyboard["inline_keyboard"] for button in row
        ))

    def test_create_ticket_and_notify_owner(self):
        callback = {
            "id": "cb-1",
            "data": "sp:new:feature",
            "from": {"id": 123},
            "message": {"chat": {"id": 123, "type": "private"}},
        }
        self.assertTrue(support_service.handle_support_callback(self.bot, callback))
        message = {"chat": {"id": 123, "type": "private"},
                   "from": {"id": 123}, "text": "قابلیت گزارش‌گیری اضافه شود"}
        self.assertTrue(support_service.handle_support_message(self.bot, message))
        with support_service._db() as db:
            row = db.execute("SELECT * FROM mg_support_tickets").fetchone()
        self.assertEqual(row["category"], "feature")
        self.assertEqual(row["status"], "open")
        self.assertEqual(row["user_id"], "123")
        self.assertTrue(any(chat_id == "9001" for chat_id, _, _ in self.bot.sent))

    def test_owner_can_reply_to_ticket(self):
        with support_service._db() as db:
            db.execute(
                "INSERT INTO mg_support_tickets(user_id,category,body,status,created_at,updated_at) "
                "VALUES('123','bug','test','open','now','now')"
            )
        message = {"chat": {"id": 9001, "type": "private"},
                   "from": {"id": 9001}, "text": "/supportreply 1 مشکل بررسی شد"}
        self.assertTrue(support_service.handle_support_message(self.bot, message))
        with support_service._db() as db:
            row = db.execute("SELECT status,owner_reply FROM mg_support_tickets WHERE id=1").fetchone()
        self.assertEqual(row["status"], "answered")
        self.assertEqual(row["owner_reply"], "مشکل بررسی شد")

    def test_non_owner_cannot_manage_ticket(self):
        with support_service._db() as db:
            db.execute(
                "INSERT INTO mg_support_tickets(user_id,category,body,status,created_at,updated_at) "
                "VALUES('123','vip','VIP','open','now','now')"
            )
        message = {"chat": {"id": 555, "type": "private"},
                   "from": {"id": 555}, "text": "/supportvip 1 30"}
        self.assertTrue(support_service.handle_support_message(self.bot, message))
        with support_service._db() as db:
            row = db.execute("SELECT status FROM mg_support_tickets WHERE id=1").fetchone()
        self.assertEqual(row["status"], "open")


if __name__ == "__main__":
    unittest.main()
