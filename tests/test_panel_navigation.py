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
        self.photos = []
        self.acknowledged = []
        self.callback_answers = []
        self.fail_edit = False
        self.deleted = []

    def answer_callback(self, callback_id, *args, **kwargs):
        self.acknowledged.append(callback_id)
        self.callback_answers.append((callback_id, args, kwargs))

    def edit_message_text(self, chat_id, message_id, text, **kwargs):
        self.edits.append((chat_id, message_id, text, kwargs))
        if self.fail_edit:
            raise RuntimeError("temporary edit failure")

    def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))

    def send_photo(self, chat_id, photo, **kwargs):
        self.photos.append((chat_id, photo, kwargs))

    def send_message(self, *args, **kwargs):
        self.sent.append((args, kwargs))
        return {"message_id": 77 + len(self.sent)}


class PanelNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        main.init_db()

    def setUp(self):
        main.PANEL_MESSAGE_IDS.clear()
        main.PANEL_MESSAGE_SECTIONS.clear()
        main.PANEL_MESSAGE_OWNERS.clear()
        main.PANEL_AUX_MESSAGE_IDS.clear()
        main.PANEL_SESSIONS.clear()
        with main.connect() as db:
            db.execute("DELETE FROM settings WHERE key LIKE 'panel_%'")
        self._aux_loader_patcher = patch(
            "main._load_panel_aux_message",
            side_effect=lambda chat_id: main.PANEL_AUX_MESSAGE_IDS.get(str(chat_id)),
        )
        self._aux_loader_patcher.start()

    def tearDown(self):
        self._aux_loader_patcher.stop()

    def callback(self, section, chat_type="private", user_id=12345):
        main.PANEL_MESSAGE_IDS["12345"] = 77
        main.PANEL_MESSAGE_SECTIONS["12345"] = "home"
        main.PANEL_MESSAGE_OWNERS["12345"] = "12345"
        main._save_panel_session(
            12345, 77, section="home", controller_id="12345", history=[]
        )
        return {
            "id": "callback-1",
            "data": "mg:" + section,
            "from": {"id": user_id, "username": "masih_Hack"},
            "message": {
                "message_id": 77,
                "chat": {"id": 12345, "type": chat_type},
            },
        }

    def test_section_edits_original_root_panel_without_sending(self):
        bot = FakeBot()
        with patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, self.callback("assistant"))

        self.assertTrue(handled)
        self.assertEqual(len(bot.edits), 1)
        self.assertEqual(bot.edits[0][1], 77)
        self.assertIn("پاسخ‌گوی داخلی", bot.edits[0][2])
        self.assertEqual(bot.sent, [])
        self.assertEqual(main.PANEL_MESSAGE_IDS["12345"], 77)
        self.assertEqual(bot.acknowledged, ["callback-1"])

    def test_group_moderation_button_toggles_real_saved_filter(self):
        bot = FakeBot()
        bot.get_chat_member = lambda chat_id, user_id: {"status": "administrator"}
        callback = self.callback("toggle_filter:link", chat_type="supergroup", user_id=456)
        callback["from"]["username"] = "group_manager"
        main.PANEL_MESSAGE_OWNERS["12345"] = "456"
        main._save_panel_session(12345, 77, controller_id="456")
        settings = {"moderation_filters": {"link": True}}
        with patch("main.OWNER_ID", 0), patch("main.OWNER_USERNAME", ""), \
             patch("main.TOKEN", "999:secret"), patch("main.is_bot_admin", return_value=False), \
             patch("main.is_group_admin", return_value=True), \
             patch("main._panel_group_subscription_active", return_value=True), \
             patch("main.get_group_settings", return_value=settings), \
             patch("main.set_group_settings") as save_settings, \
             patch("main.log_action") as audit:
            handled = main.handle_panel_callback(bot, callback)

        self.assertTrue(handled)
        self.assertFalse(settings["moderation_filters"]["link"])
        save_settings.assert_called_once()
        audit.assert_called_once()
        self.assertEqual(audit.call_args.args[1], "group_setting_changed")
        self.assertIn("key=moderation_filters.link", audit.call_args.args[2])
        self.assertIn("old=1; new=0", audit.call_args.args[2])
        self.assertEqual(len(bot.edits), 1)
        markup = bot.edits[0][3]["reply_markup"]["inline_keyboard"]
        self.assertTrue(any(row[0]["callback_data"] == "mg:toggle_filter:link" and row[0]["text"].startswith("⚪") for row in markup))

    def test_filter_change_requires_confirmation_before_persisting(self):
        bot = FakeBot()
        callback = self.callback("toggle_filter:link", chat_type="supergroup", user_id=456)
        callback["from"]["username"] = "group_manager"
        main.PANEL_MESSAGE_OWNERS["12345"] = "456"
        main._save_panel_session(12345, 77, controller_id="456")
        settings = {"moderation_filters": {"link": True}}
        with patch("main.OWNER_ID", 0), patch("main.OWNER_USERNAME", ""), patch("main.TOKEN", "999:secret"), \\
             patch("main.is_bot_admin", return_value=False), patch("main.is_group_admin", return_value=True), \\
             patch("main._panel_group_subscription_active", return_value=True), \\
             patch("main.get_group_settings", return_value=settings), patch("main.set_group_settings") as save:
            self.assertTrue(main.handle_panel_callback(bot, callback))
        save.assert_not_called()
        self.assertTrue(settings["moderation_filters"]["link"])
        self.assertIn("تأیید تغییر امنیتی", bot.edits[-1][2])
        markup = bot.edits[-1][3]["reply_markup"]["inline_keyboard"]
        self.assertEqual(markup[0][0]["callback_data"], "mg:confirm_filter")
        self.assertEqual(markup[1][0]["callback_data"], "mg:cancel_filter")

    def test_confirm_filter_applies_pending_change_and_audits(self):
        bot = FakeBot()
        callback = self.callback("confirm_filter", chat_type="supergroup", user_id=456)
        callback["from"]["username"] = "group_manager"
        main.PANEL_MESSAGE_OWNERS["12345"] = "456"
        main._save_panel_session(12345, 77, controller_id="456", pending_filter_action=["toggle", "link"])
        settings = {"moderation_filters": {"link": True}}
        with patch("main.OWNER_ID", 0), patch("main.OWNER_USERNAME", ""), patch("main.TOKEN", "999:secret"), \\
             patch("main.is_bot_admin", return_value=False), patch("main.is_group_admin", return_value=True), \\
             patch("main._panel_group_subscription_active", return_value=True), \\
             patch("main.get_group_settings", return_value=settings), patch("main.set_group_settings") as save, \\
             patch("main.log_action") as audit:
            self.assertTrue(main.handle_panel_callback(bot, callback))
        self.assertFalse(settings["moderation_filters"]["link"])
        save.assert_called_once()
        audit.assert_called_once()
        self.assertIn("old=1; new=0", audit.call_args.args[2])
        self.assertIsNone(main._load_panel_session(12345, 77).get("pending_filter_action"))

    def test_cancel_filter_discards_pending_change(self):
        bot = FakeBot()
        callback = self.callback("cancel_filter", chat_type="supergroup", user_id=456)
        callback["from"]["username"] = "group_manager"
        main.PANEL_MESSAGE_OWNERS["12345"] = "456"
        main._save_panel_session(12345, 77, controller_id="456", pending_filter_action=["toggle", "link"])
        settings = {"moderation_filters": {"link": True}}
        with patch("main.OWNER_ID", 0), patch("main.OWNER_USERNAME", ""), patch("main.TOKEN", "999:secret"), \\
             patch("main.is_bot_admin", return_value=False), patch("main.is_group_admin", return_value=True), \\
             patch("main._panel_group_subscription_active", return_value=True), \\
             patch("main.get_group_settings", return_value=settings), patch("main.set_group_settings") as save:
            self.assertTrue(main.handle_panel_callback(bot, callback))
        save.assert_not_called()
        self.assertTrue(settings["moderation_filters"]["link"])
        self.assertIsNone(main._load_panel_session(12345, 77).get("pending_filter_action"))

    def test_group_setup_panel_shows_live_permission_checklist(self):
        bot = FakeBot()
        bot.get_chat_member = lambda chat_id, user_id: {
            "status": "administrator",
            "can_delete_messages": True,
            "can_restrict_members": True,
            "can_invite_users": False,
            "can_pin_messages": True,
            "can_change_info": False,
        }
        callback = self.callback("group_setup", chat_type="supergroup", user_id=456)
        callback["from"]["username"] = "group_manager"
        main.PANEL_MESSAGE_OWNERS["12345"] = "456"
        main._save_panel_session(12345, 77, controller_id="456")
        with patch("main.OWNER_ID", 0), patch("main.OWNER_USERNAME", ""), patch("main.TOKEN", "999:secret"), patch("main.is_bot_admin", return_value=False), patch("main.is_group_admin", return_value=True):
            handled = main.handle_panel_callback(bot, callback)

        self.assertTrue(handled)
        self.assertEqual(len(bot.edits), 1)
        body = bot.edits[0][2]
        self.assertIn("راه‌اندازی حرفه‌ای مسیح گارد", body)
        self.assertIn("حذف پیام‌های متخلف", body)
        self.assertIn("ربات مدیر گروه است", body)
        self.assertIn("مدیریت دعوت اعضا", body)
        self.assertIn("\n━━━━━━━━━━━━━━━━━━\n", body)
        self.assertNotIn("\\n", body)


    def test_group_tools_panel_uses_live_tool_callbacks(self):
        bot = FakeBot()
        callback = self.callback("group_tools", chat_type="supergroup")
        with patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, callback)
        self.assertTrue(handled)
        markup = bot.edits[0][3]["reply_markup"]["inline_keyboard"]
        callbacks = [button.get("callback_data", "") for row in markup for button in row]
        self.assertIn("gt:welcome", callbacks)
        self.assertIn("gt:stats", callbacks)
        self.assertIn("gt:tag:active", callbacks)
        self.assertIn("gt:aliases", callbacks)

    def test_home_restores_root_panel_in_place(self):
        bot = FakeBot()
        with patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, self.callback("home"))

        self.assertTrue(handled)
        self.assertEqual(len(bot.edits), 1)
        self.assertEqual(bot.edits[0][1], 77)
        self.assertEqual(bot.edits[0][2], main.PUBLIC_PANEL_TEXT)
        self.assertEqual(bot.sent, [])
        self.assertEqual(main.PANEL_MESSAGE_IDS["12345"], 77)
        self.assertEqual(main.PANEL_MESSAGE_SECTIONS["12345"], "home")


    def test_back_after_submenu_edits_same_root_message(self):
        bot = FakeBot()
        opened = self.callback("assistant")
        with patch("main.is_bot_admin", return_value=False):
            self.assertTrue(main.handle_panel_callback(bot, opened))
        self.assertEqual(len(bot.edits), 1)
        self.assertEqual(bot.sent, [])

        back = dict(opened)
        back["id"] = "callback-back"
        back["data"] = "mg:home"
        # The callback originates from the same root panel message.
        with patch("main.is_bot_admin", return_value=False):
            self.assertTrue(main.handle_panel_callback(bot, back))

        self.assertEqual(len(bot.edits), 2)
        self.assertEqual(bot.edits[-1][1], 77)
        self.assertEqual(bot.edits[-1][2], main.PUBLIC_PANEL_TEXT)
        self.assertEqual(bot.sent, [])
        self.assertEqual(bot.deleted, [])
        self.assertEqual(main.PANEL_MESSAGE_SECTIONS["12345"], "home")

    def test_repeated_back_is_idempotent_and_never_sends_duplicate(self):
        bot = FakeBot()
        callback = self.callback("home")
        with patch("main.is_bot_admin", return_value=False):
            self.assertTrue(main.handle_panel_callback(bot, callback))
            callback["id"] = "callback-back-again"
            self.assertTrue(main.handle_panel_callback(bot, callback))

        self.assertEqual(len(bot.edits), 2)
        self.assertTrue(all(edit[1] == 77 for edit in bot.edits))
        self.assertEqual(bot.sent, [])
        self.assertEqual(bot.deleted, [])
        self.assertEqual(main.PANEL_MESSAGE_IDS["12345"], 77)

    def test_back_from_legacy_auxiliary_message_restores_root_and_cleans_aux(self):
        bot = FakeBot()
        main.PANEL_AUX_MESSAGE_IDS["12345"] = 88
        callback = self.callback("home")
        callback["message"]["message_id"] = 88
        with patch("main.is_bot_admin", return_value=False):
            self.assertTrue(main.handle_panel_callback(bot, callback))

        self.assertEqual(len(bot.edits), 1)
        self.assertEqual(bot.edits[0][1], 77)
        self.assertEqual(bot.edits[0][2], main.PUBLIC_PANEL_TEXT)
        self.assertEqual(bot.deleted, [(12345, 88)])
        self.assertNotIn("12345", main.PANEL_AUX_MESSAGE_IDS)
        self.assertEqual(bot.sent, [])

    def test_each_panel_request_creates_an_independent_interactive_message(self):
        main.PANEL_MESSAGE_IDS.clear()
        main.PANEL_MESSAGE_SECTIONS.clear()
        main.PANEL_MESSAGE_OWNERS.clear()
        bot = FakeBot()

        with patch("main._panel_role", return_value="public"):
            main.send_public_panel(bot, 12345, 12345, chat={"id": 12345, "type": "private"}, sender={"id": 12345})
            first_id = main.PANEL_MESSAGE_IDS["12345"]
            main.send_public_panel(bot, 12345, 12345, chat={"id": 12345, "type": "private"}, sender={"id": 12345})
            second_id = main.PANEL_MESSAGE_IDS["12345"]

        self.assertEqual(len(bot.sent), 2)
        self.assertEqual(bot.edits, [])
        self.assertNotEqual(first_id, second_id)
        self.assertEqual(main._load_panel_session(12345, first_id)["controller_id"], "12345")
        self.assertEqual(main._load_panel_session(12345, second_id)["controller_id"], "12345")
        self.assertEqual(bot.deleted, [])


    def test_section_navigation_and_back_edit_the_same_root_message(self):
        bot = FakeBot()
        with patch("main.is_bot_admin", return_value=False):
            main.handle_panel_callback(bot, self.callback("assistant"))
        self.assertEqual(main.PANEL_MESSAGE_IDS["12345"], 77)
        self.assertEqual(bot.sent, [])
        self.assertEqual(len(bot.edits), 1)

        back = self.callback("home")
        with patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, back)

        self.assertTrue(handled)
        self.assertEqual(bot.deleted, [])
        self.assertEqual(bot.sent, [])
        self.assertEqual(len(bot.edits), 2)
        self.assertEqual(bot.edits[-1][1], 77)
        self.assertEqual(bot.edits[-1][2], main.PUBLIC_PANEL_TEXT)
        self.assertEqual(main.PANEL_MESSAGE_IDS["12345"], 77)


    def test_submenu_to_submenu_edits_same_root_message_without_send_delete(self):
        bot = FakeBot()
        with patch("main.is_bot_admin", return_value=False):
            main.handle_panel_callback(bot, self.callback("assistant"))
        first_message_count = len(bot.sent)

        next_callback = self.callback("commands")
        with patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, next_callback)

        self.assertTrue(handled)
        self.assertEqual(len(bot.sent), first_message_count)
        self.assertEqual(bot.deleted, [])
        self.assertEqual(len(bot.edits), 2)
        self.assertEqual(bot.edits[-1][1], 77)
        self.assertEqual(bot.edits[-1][2], main.HELP)
        self.assertEqual(main.PANEL_MESSAGE_IDS["12345"], 77)

    def test_unknown_old_message_cannot_control_any_panel(self):
        bot = FakeBot()
        main.PANEL_MESSAGE_IDS["12345"] = 77
        main.PANEL_MESSAGE_SECTIONS["12345"] = "home"
        main.PANEL_MESSAGE_OWNERS["12345"] = "12345"
        main.PANEL_AUX_MESSAGE_IDS["12345"] = 88
        stale = {
            "id": "stale-callback",
            "data": "mg:home",
            "from": {"id": 12345},
            "message": {"message_id": 999999, "chat": {"id": 12345, "type": "private"}},
        }
        with patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, stale)
        self.assertTrue(handled)
        self.assertEqual(bot.sent, [])
        self.assertEqual(bot.edits, [])
        self.assertTrue(bot.callback_answers[-1][2].get("show_alert"))

    def test_groups_list_opens_without_add_group_or_channel_actions(self):
        bot = FakeBot()
        db = __import__("unittest").mock.MagicMock()
        db.__enter__.return_value = db
        db.execute.return_value.fetchall.return_value = []
        with patch("main.connect", return_value=db), patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, self.callback("groups"))

        self.assertTrue(handled)
        self.assertEqual(len(bot.edits), 1)
        self.assertEqual(bot.sent, [])
        self.assertIn("هنوز گروهی", bot.edits[0][2])
        markup = bot.edits[0][3]["reply_markup"]["inline_keyboard"]
        self.assertEqual(markup[0][0]["callback_data"], "mg:back")

    def test_new_panel_does_not_invalidate_an_older_panel(self):
        bot = FakeBot()
        with patch("main._panel_role", return_value="public"):
            main.send_public_panel(bot, 12345, 12345, chat={"id": 12345, "type": "private"}, sender={"id": 12345})
            first_id = main.PANEL_MESSAGE_IDS["12345"]
            main.send_public_panel(bot, 12345, 12345, chat={"id": 12345, "type": "private"}, sender={"id": 12345})
            second_id = main.PANEL_MESSAGE_IDS["12345"]

        for message_id in (first_id, second_id):
            callback = {
                "id": "panel-" + str(message_id),
                "data": "mg:assistant",
                "from": {"id": 12345},
                "message": {"message_id": message_id, "chat": {"id": 12345, "type": "private"}},
            }
            self.assertTrue(main.handle_panel_callback(bot, callback))

        self.assertEqual([edit[1] for edit in bot.edits], [first_id, second_id])
        self.assertEqual(bot.sent and len(bot.sent), 2)

    def test_private_ordinary_chat_gets_assistant_reply_without_trial(self):
        bot = FakeBot()
        message = {
            "text": "سلام چطوری",
            "chat": {"id": 12345, "type": "private"},
            "from": {"id": 12345, "username": "masih_Hack"},
        }
        with patch("main.upsert_user"), patch("main.record_new_members"), \
             patch("main.moderate_group_content", return_value=False), \
             patch("main.access_status", return_value=(False, None)), \
             patch("main.handle_group_message", return_value=False), \
             patch("main.handle_mafia_message", return_value=False), \
             patch("main.is_bot_admin", return_value=False), patch("main.log_action"):
            main.handle_message(bot, message)

        self.assertEqual(len(bot.sent), 1)
        self.assertIn("سلام", bot.sent[0][0][1])

    def test_failed_root_edit_does_not_send_duplicate_message(self):
        bot = FakeBot()
        bot.fail_edit = True
        callback = self.callback("assistant")
        with patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, callback)

        self.assertTrue(handled)
        self.assertEqual(len(bot.edits), 1)
        self.assertEqual(bot.edits[0][1], 77)
        self.assertEqual(bot.sent, [])
        self.assertEqual(main.PANEL_MESSAGE_IDS["12345"], 77)

    def test_bare_bot_call_gets_assistant_reply(self):
        bot = FakeBot()
        message = {
            "text": "ربات",
            "chat": {"id": 12345, "type": "private"},
            "from": {"id": 12345, "username": "masih_Hack"},
        }
        with patch("main.upsert_user"), patch("main.record_new_members"), patch("main.moderate_group_content", return_value=False), patch("main.handle_mafia_message", return_value=False):
            main.handle_message(bot, message)
        self.assertEqual(len(bot.sent), 1)
        self.assertIn("سلام", bot.sent[0][0][1])

    def test_panel_keyboard_uses_telegram_style_emoji_labels(self):
        labels = [
            button.get("text", "")
            for row in main.PANEL_INLINE_KEYBOARD["inline_keyboard"]
            for button in row
        ]
        self.assertTrue(all(label and not label[0].isalnum() for label in labels))
        self.assertTrue(any("🎮" in label for label in labels))
        self.assertTrue(any("👑" in label for label in labels))

    def test_bare_panel_request_is_available_to_ordinary_group_member(self):
        bot = FakeBot()
        message = {
            "text": "پنل",
            "chat": {"id": -100, "type": "group"},
            "from": {"id": 12345, "username": "regular_user"},
        }
        with patch("main.upsert_user"), patch("main.send_public_panel") as public_panel, patch("main._panel_request_allowed", return_value=False):
            main.handle_message(bot, message)
        public_panel.assert_called_once()
        self.assertEqual(bot.sent, [])

    def test_group_admin_can_open_panel_without_group_subscription(self):
        bot = FakeBot()
        chat = {"id": -100, "type": "supergroup"}
        sender = {"id": 456, "username": "group_manager"}
        with patch("main.OWNER_ID", 0), patch("main.OWNER_USERNAME", ""), \
             patch("main.is_bot_admin", return_value=False), \
             patch("main.is_group_admin", return_value=True), \
             patch("main._panel_group_subscription_active", return_value=False):
            self.assertTrue(main._panel_request_allowed(bot, chat, sender))
    def test_panel_request_phrase_opens_main_panel_for_authorized_group_admin(self):
        bot = FakeBot()
        message = {
            "text": "پنل رو بیار بالا",
            "chat": {"id": -100, "type": "group"},
            "from": {"id": 12345, "username": "group_admin"},
        }
        with patch("main.upsert_user"), patch("main._panel_request_allowed", return_value=True), patch("main.send_public_panel") as public_panel:
            main.handle_message(bot, message)
        public_panel.assert_called_once()

    def test_group_admin_home_contains_dashboard_and_vip_sections(self):
        bot = FakeBot()
        chat = {"id": -100, "type": "supergroup", "title": "گروه آزمایشی"}
        sender = {"id": 456, "username": "group_manager"}
        with patch("main._panel_role", return_value="group_admin"):
            keyboard = main._panel_home_keyboard(bot, chat, sender)
        callbacks = [button.get("callback_data") for row in keyboard["inline_keyboard"] for button in row]
        self.assertIn("mg:group_dashboard", callbacks)
        self.assertIn("mg:group_vip", callbacks)

    def test_group_dashboard_callback_renders_status_page(self):
        bot = FakeBot()
        callback = self.callback("group_dashboard", chat_type="supergroup", user_id=12345)
        with patch("main.is_bot_admin", return_value=False), \
             patch("main.is_group_admin", return_value=True), \
             patch("main._group_dashboard_text", return_value="داشبورد آزمایشی"):
            self.assertTrue(main.handle_panel_callback(bot, callback))
        self.assertEqual(len(bot.edits), 1)
        self.assertIn("داشبورد آزمایشی", bot.edits[0][2])

    def test_group_vip_callback_renders_group_entitlement(self):
        bot = FakeBot()
        callback = self.callback("group_vip", chat_type="supergroup", user_id=12345)
        with patch("main.is_bot_admin", return_value=False), \
             patch("main.is_group_admin", return_value=True), \
             patch("main._group_vip_text", return_value="وضعیت VIP آزمایشی"):
            self.assertTrue(main.handle_panel_callback(bot, callback))
        self.assertEqual(len(bot.edits), 1)
        self.assertIn("وضعیت VIP آزمایشی", bot.edits[0][2])

    def test_group_panel_controller_can_navigate(self):
        bot = FakeBot()
        with patch("main._load_panel_state", return_value=(77, "home")), patch("main._load_panel_owner", return_value="12345"), patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, self.callback("assistant", chat_type="group"))
        self.assertTrue(handled)
        self.assertEqual(len(bot.edits), 1)
        self.assertEqual(bot.sent, [])
        self.assertIn("پاسخ‌گوی داخلی", bot.edits[0][2])

    def test_other_group_member_cannot_control_panel(self):
        bot = FakeBot()
        with patch("main._load_panel_state", return_value=(77, "home")), patch("main._load_panel_owner", return_value="12345"), patch("main.is_bot_admin", return_value=False):
            handled = main.handle_panel_callback(bot, self.callback("home", chat_type="group", user_id=98765))
        self.assertTrue(handled)
        self.assertEqual(bot.edits, [])
        self.assertEqual(bot.sent, [])
        self.assertIn("فقط کاربری", bot.callback_answers[-1][1][0])
        self.assertTrue(bot.callback_answers[-1][2].get("show_alert"))

    def test_non_panel_namespace_button_on_panel_is_controller_protected(self):
        bot = FakeBot()
        callback = self.callback("game:move", chat_type="group", user_id=98765)
        with patch("main._load_panel_state", return_value=(77, "games")), patch("main._load_panel_owner", return_value="12345"):
            rejected = main.reject_non_controller_panel_callback(bot, callback)
        self.assertTrue(rejected)
        self.assertIn("فقط کاربری", bot.callback_answers[-1][1][0])

    def test_panel_controller_can_use_non_panel_namespace_button(self):
        bot = FakeBot()
        callback = self.callback("game:move", chat_type="group", user_id=12345)
        with patch("main._load_panel_state", return_value=(77, "games")), patch("main._load_panel_owner", return_value="12345"):
            rejected = main.reject_non_controller_panel_callback(bot, callback)
        self.assertFalse(rejected)
        self.assertEqual(bot.callback_answers, [])

    def test_every_main_panel_callback_opens_a_working_section(self):
        callback_data = [
            button["callback_data"]
            for row in main.PANEL_INLINE_KEYBOARD["inline_keyboard"]
            for button in row
            if "callback_data" in button
        ]
        for data in callback_data:
            with self.subTest(callback=data):
                bot = FakeBot()
                with patch("main._load_panel_state", return_value=(77, "home")), patch("main._load_panel_owner", return_value="12345"), patch("main.is_bot_admin", return_value=False):
                    handled = main.handle_panel_callback(bot, self.callback(data.split(":", 1)[1]))
                self.assertTrue(handled)
                self.assertTrue(bot.edits, f"{data} did not edit the stable root panel")

    def test_media_section_exposes_real_queue_controls(self):
        bot = FakeBot()
        with patch("main._load_panel_state", return_value=(77, "home")), patch("main._load_panel_owner", return_value="12345"), patch("main.is_bot_admin", return_value=False):
            main.handle_panel_callback(bot, self.callback("media", chat_type="group"))
        keyboard = bot.edits[-1][3]["reply_markup"]["inline_keyboard"]
        callback_values = [button.get("callback_data") for row in keyboard for button in row]
        self.assertIn("md:play", callback_values)
        self.assertIn("md:next", callback_values)
        self.assertIn("md:list", callback_values)
        self.assertIn("md:stop", callback_values)

    def test_fortune_panel_button_sends_an_image(self):
        bot = FakeBot()
        with patch("main._load_panel_state", return_value=(77, "home")), patch("main._load_panel_owner", return_value="12345"), patch("main.is_bot_admin", return_value=False), patch("main.access_status", return_value=(True, None)), patch("main.create_fortune_card", return_value=("/tmp/fortune-test.png", "فال آزمایشی", "متن")), patch("main.os.remove"):
            handled = main.handle_panel_callback(bot, self.callback("fortune", chat_type="group"))
        self.assertTrue(handled)
        self.assertEqual(len(bot.photos), 1)
        self.assertEqual(bot.photos[0][0], 12345)

    def test_all_main_panel_buttons_have_live_callback_routes(self):
        callback_data = [
            button["callback_data"]
            for row in main.PANEL_INLINE_KEYBOARD["inline_keyboard"]
            for button in row
            if "callback_data" in button
        ]
        for data in callback_data:
            with self.subTest(callback=data):
                bot = FakeBot()
                with patch("main._load_panel_state", return_value=(77, "home")), patch("main._load_panel_owner", return_value="12345"), patch("main.is_bot_admin", return_value=False):
                    handled = main.handle_panel_callback(bot, self.callback(data.split(":", 1)[1]))
                self.assertTrue(handled)
                self.assertTrue(bot.sent or bot.edits, f"{data} did not render a section page")

    def test_owner_submenu_buttons_have_live_callback_routes(self):
        for section in ("owner_admins", "owner_stats", "owner_admin_help", "owner_access"):
            with self.subTest(section=section):
                bot = FakeBot()
                with patch("main.OWNER_ID", "12345"), patch("main._load_panel_state", return_value=(77, "home")), patch("main._load_panel_owner", return_value="12345"), patch("main.is_bot_admin", return_value=False):
                    handled = main.handle_panel_callback(bot, self.callback(section))
                self.assertTrue(handled)
                self.assertTrue(bot.sent or bot.edits, f"{section} did not render")

    def test_observed_group_is_registered_for_add_group_picker(self):
        from group_access import register_group
        message = {"chat": {"id": -777, "type": "supergroup", "title": "گروه آزمایشی"}}
        self.assertTrue(register_group(message))
        with main.connect() as db:
            row = db.execute("SELECT chat_id,title FROM groups WHERE chat_id=?", ("-777",)).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["title"], "گروه آزمایشی")

    def test_panel_has_no_add_group_or_add_channel_buttons(self):
        labels = [
            button.get("text", "")
            for row in main.PANEL_INLINE_KEYBOARD["inline_keyboard"]
            for button in row
        ]
        self.assertFalse(any("افزودن" in label for label in labels))
        self.assertFalse(any("mg:add_group" in str(button) or "mg:add_channel" in str(button)
                             for row in main.PANEL_INLINE_KEYBOARD["inline_keyboard"] for button in row))

    def test_bottom_quick_button_is_short_persian_label(self):
        self.assertEqual(main.PUBLIC_PANEL_KEYBOARD["keyboard"][0][0]["text"], "پنل")


    def test_ping_works_without_trial_access(self):
        bot = FakeBot()
        message = {
            "text": "/ping",
            "chat": {"id": 12345, "type": "private"},
            "from": {"id": 12345, "username": "regular_user"},
        }
        with patch("main.upsert_user"), patch("main.record_new_members"), \
             patch("main.moderate_group_content", return_value=False), \
             patch("main.access_status", return_value=(False, None)):
            main.handle_message(bot, message)
        self.assertEqual(len(bot.sent), 1)
        self.assertIn("فعال است", bot.sent[0][0][1])

    def test_private_ordinary_chat_gets_assistant_reply_with_access(self):
        bot = FakeBot()
        message = {
            "text": "سلام چطوری",
            "chat": {"id": 12345, "type": "private"},
            "from": {"id": 12345, "username": "regular_user"},
        }
        with patch("main.upsert_user"), patch("main.record_new_members"), \
             patch("main.moderate_group_content", return_value=False), \
             patch("main.access_status", return_value=(True, None)), \
             patch("main.handle_group_message", return_value=False), \
             patch("main.handle_private_font_message", return_value=False), \
             patch("main.handle_mafia_message", return_value=False), \
             patch("main.is_bot_admin", return_value=False), \
             patch("main.log_action"):
            main.handle_message(bot, message)
        self.assertEqual(len(bot.sent), 1)
        self.assertIn("سلام", bot.sent[0][0][1])

    def test_owner_start_does_not_consume_free_trial(self):
        bot = FakeBot()
        message = {
            "text": "/start",
            "chat": {"id": 555, "type": "private"},
            "from": {"id": 555, "username": "Masih_Hack"},
        }
        with patch("main.OWNER_ID", 0), patch("main.OWNER_USERNAME", "masih_hack"), \
             patch("main.upsert_user"), patch("main.record_new_members"), \
             patch("main.moderate_group_content", return_value=False), \
             patch("main.access_status", return_value=(False, None)), \
             patch("main.start_trial_once") as start_trial, patch("main.log_action"):
            main.handle_message(bot, message)
        start_trial.assert_not_called()
        self.assertIn("دسترسی مالک اصلی", bot.sent[0][0][1])


    def test_back_pops_one_page_at_a_time_through_nested_sections(self):
        bot = FakeBot()
        callback = self.callback("assistant")
        with patch("main.is_bot_admin", return_value=False):
            self.assertTrue(main.handle_panel_callback(bot, callback))

            callback["id"] = "callback-commands"
            callback["data"] = "mg:commands"
            self.assertTrue(main.handle_panel_callback(bot, callback))
            self.assertEqual(main.PANEL_MESSAGE_SECTIONS["12345"], "commands")

            callback["id"] = "callback-back-1"
            callback["data"] = "mg:back"
            self.assertTrue(main.handle_panel_callback(bot, callback))
            self.assertEqual(main.PANEL_MESSAGE_SECTIONS["12345"], "assistant")
            self.assertIn("پاسخ‌گوی داخلی", bot.edits[-1][2])

            callback["id"] = "callback-back-2"
            self.assertTrue(main.handle_panel_callback(bot, callback))
            self.assertEqual(main.PANEL_MESSAGE_SECTIONS["12345"], "home")
            self.assertEqual(bot.edits[-1][2], main.PUBLIC_PANEL_TEXT)

        self.assertEqual(len(bot.sent), 0)
        self.assertTrue(all(edit[1] == 77 for edit in bot.edits))


if __name__ == "__main__":
    unittest.main()
