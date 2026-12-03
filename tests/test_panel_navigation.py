import sys
import types
import unittest
from unittest.mock import patch

# The panel handler itself makes no HTTP requests; keep this focused unit test
# independent of the runtime requests package used by the bot process.
fake_requests = types.ModuleType("requests")
fake_requests.Session = lambda: None
fake_requests.post = lambda *args, **kwargs: None
fake_requests.get = lambda *args, **kwargs: None
sys.modules.setdefault("requests", fake_requests)

import main


class FakeBot:
    def __init__(self):
        self.edits = []
        self.sent = []
        self.acknowledged = []
        self.fail_edit = False
        self.deleted = []

    def answer_callback(self, callback_id, *args, **kwargs):
        self.acknowledged.append(callback_id)

    def edit_message_text(self, chat_id, message_id, text, **kwargs):
        self.edits.append((chat_id, message_id, text, kwargs))
        if self.fail_edit:
            raise RuntimeError("temporary edit failure")

    def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))

    def send_message(self, *args, **kwargs):
        self.sent.append((args, kwargs))
        return {"message_id": 77 + len(self.sent)}


class PanelNavigationTests(unittest.TestCase):
    def callback(self, section):
        return {
            "id": "callback-1",
            "data": "mg:" + section,
            "from": {"id": 12345, "username": "regular_user"},
            "message": {
                "message_id": 77,
                "chat": {"id": 12345, "type": "private"},
            },
        }

    def test_section_replaces_existing_panel_without_sending_new_message(self):
        bot = FakeBot()
        with patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, self.callback("assistant"))

        self.assertTrue(handled)
        self.assertEqual(len(bot.edits), 1)
        self.assertEqual(bot.sent, [])
        self.assertEqual(bot.edits[0][0:2], (12345, 77))
        self.assertIn("دستیار فارسی", bot.edits[0][2])
        self.assertEqual(bot.acknowledged, ["callback-1"])

    def test_home_returns_to_same_message(self):
        bot = FakeBot()
        with patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, self.callback("home"))

        self.assertTrue(handled)
        self.assertEqual(len(bot.edits), 1)
        self.assertEqual(bot.sent, [])
        self.assertEqual(bot.edits[0][2], main.PUBLIC_PANEL_TEXT)
        self.assertEqual(bot.edits[0][3]["reply_markup"], main.PANEL_INLINE_KEYBOARD)


    def test_panel_button_reopens_at_bottom_without_stacking_panels(self):
        main.PANEL_MESSAGE_IDS.clear()
        main.PANEL_MESSAGE_SECTIONS.clear()
        bot = FakeBot()

        main.send_public_panel(bot, 12345)
        first_id = main.PANEL_MESSAGE_IDS["12345"]
        main.send_public_panel(bot, 12345)

        self.assertEqual(len(bot.sent), 2)
        self.assertEqual(bot.deleted, [(12345, first_id)])
        self.assertEqual(main.PANEL_MESSAGE_IDS["12345"], 79)

    def test_add_group_button_opens_empty_group_picker_in_same_message(self):
        bot = FakeBot()
        db = __import__("unittest").mock.MagicMock()
        db.__enter__.return_value = db
        db.execute.return_value.fetchall.return_value = []
        with patch("main.connect", return_value=db), patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, self.callback("add_group"))

        self.assertTrue(handled)
        self.assertEqual(len(bot.edits), 1)
        self.assertEqual(bot.sent, [])
        self.assertIn("هنوز گروهی", bot.edits[0][2])
        self.assertEqual(
            bot.edits[0][3]["reply_markup"]["inline_keyboard"][0][0]["url"],
            main.BALE_PROFILE_URL,
        )

    def test_deleted_panel_is_replaced_if_old_message_cannot_be_reused(self):
        main.PANEL_MESSAGE_IDS.clear()
        main.PANEL_MESSAGE_SECTIONS.clear()
        main.PANEL_MESSAGE_IDS["12345"] = 77
        main.PANEL_MESSAGE_SECTIONS["12345"] = "assistant"
        bot = FakeBot()

        main.send_public_panel(bot, 12345)

        self.assertEqual(bot.deleted, [(12345, 77)])
        self.assertEqual(len(bot.sent), 1)
        self.assertEqual(main.PANEL_MESSAGE_IDS["12345"], 78)

    def test_unknown_private_message_does_not_trigger_access_spam(self):
        bot = FakeBot()
        message = {
            "text": "سلام چطوری",
            "chat": {"id": 12345, "type": "private"},
            "from": {"id": 12345, "username": "regular_user"},
        }
        with patch("main.upsert_user"), patch("main.record_new_members"), \
             patch("main.moderate_group_content", return_value=False), \
             patch("main.access_status", return_value=(False, None)), \
             patch("main.handle_group_message", return_value=False), \
             patch("main.is_bot_admin", return_value=False):
            main.handle_message(bot, message)

        self.assertEqual(bot.sent, [])

    def test_panel_text_in_group_is_silent(self):
        bot = FakeBot()
        message = {
            "text": "پنل",
            "chat": {"id": -100, "type": "group"},
            "from": {"id": 12345, "username": "regular_user"},
        }
        with patch("main.upsert_user"), patch("main.record_new_members"), \
             patch("main.moderate_group_content", return_value=False), \
             patch("main.handle_group_message", return_value=False), \
             patch("main.send_public_panel") as panel:
            main.handle_message(bot, message)

        panel.assert_not_called()
        self.assertEqual(bot.sent, [])

    def test_bottom_quick_button_is_short_persian_label(self):
        self.assertEqual(main.PUBLIC_PANEL_KEYBOARD["keyboard"][0][0]["text"], "پنل")


if __name__ == "__main__":
    unittest.main()
