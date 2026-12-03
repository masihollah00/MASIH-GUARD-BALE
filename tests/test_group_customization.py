import unittest
from unittest.mock import patch

import group_tools_service as tools


class FakeBot:
    def __init__(self):
        self.sent = []
        self.answers = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 10}

    def answer_callback(self, callback_id, text="", **kwargs):
        self.answers.append((callback_id, text, kwargs))


class GroupCustomizationTests(unittest.TestCase):
    def setUp(self):
        self.bot = FakeBot()
        self.settings = {}
        self.get_patch = patch.object(tools, "get_group_settings", side_effect=lambda chat_id: dict(self.settings))
        self.set_patch = patch.object(tools, "set_group_settings", side_effect=self.save)
        self.admin_patch = patch.object(tools, "is_group_admin", return_value=True)
        self.get_patch.start()
        self.set_patch.start()
        self.admin_patch.start()

    def tearDown(self):
        self.get_patch.stop()
        self.set_patch.stop()
        self.admin_patch.stop()

    def save(self, chat_id, settings):
        self.settings = dict(settings)

    def message(self, text):
        return {
            "text": text,
            "chat": {"id": -1001, "type": "supergroup"},
            "from": {"id": 42, "username": "group_owner"},
        }

    def test_rules_are_saved_per_group(self):
        handled = tools.handle_group_tools_message(self.bot, self.message("/setrules احترام اعضا\\nبدون تبلیغ"))
        self.assertTrue(handled)
        self.assertEqual(self.settings["group_rules_text"], "احترام اعضا\\nبدون تبلیغ")
        self.assertTrue(self.settings["rules_on_join"])

    def test_rules_can_be_cleared(self):
        self.settings["group_rules_text"] = "قوانین قدیمی"
        handled = tools.handle_group_tools_message(self.bot, self.message("/clearrules"))
        self.assertTrue(handled)
        self.assertNotIn("group_rules_text", self.settings)

    def test_goodbye_template_is_saved(self):
        handled = tools.handle_group_tools_message(self.bot, self.message("/setgoodbyetext خداحافظ {name}"))
        self.assertTrue(handled)
        self.assertEqual(self.settings["goodbye_text_template"], "خداحافظ {name}")

    def test_group_panel_keeps_existing_controls_and_appends_customization(self):
        tools.handle_group_tools_message(self.bot, self.message("پنل گروه"))
        keyboard = self.bot.sent[-1][2]["reply_markup"]["inline_keyboard"]
        callbacks = [button["callback_data"] for row in keyboard for button in row]
        self.assertIn("gt:welcome", callbacks)
        self.assertIn("gt:stats", callbacks)
        self.assertIn("gt:ruleshelp", callbacks)
        self.assertIn("gt:preview", callbacks)
        self.assertIn("gt:goodbyehelp", callbacks)

    def test_non_admin_cannot_change_group_rules(self):
        with patch.object(tools, "is_group_admin", return_value=False):
            handled = tools.handle_group_tools_message(self.bot, self.message("/setrules private rules"))
        self.assertTrue(handled)
        self.assertNotIn("group_rules_text", self.settings)
        self.assertIn("فقط مدیران", self.bot.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
