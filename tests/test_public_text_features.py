import unittest
from unittest.mock import patch

from bio_service import handle_bio_request
from font_service import font_variants
from moderation_service import handle_font_request, handle_font_callback
from group_tools_service import _welcome_html
from datetime import datetime, timezone
from command_aliases import translate_persian_command, persian_help_text


class DummyBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": len(self.sent)}

    def edit_message_text(self, chat_id, message_id, text, **kwargs):
        self.edited = (chat_id, message_id, text, kwargs)
        return {"message_id": message_id}

    def answer_callback(self, callback_id, text="", **kwargs):
        self.answered = (callback_id, text, kwargs)
        return True


class PublicTextFeatureTests(unittest.TestCase):
    def test_persian_owner_subscription_commands_are_copyable_and_translate(self):
        cases = {
            "تمدید اعتبار کاربر ۱۲۳۴ ۳۰": "/grant 1234 30",
            "تمدید اشتراک گروه -۱۰۰۱۲۳ ۹۰": "/grant_group -100123 90",
            "فعال‌سازی اشتراک ۳۰": "/activate_group 30",
            "ثبت اشتراک گروه -۱۰۰۱۲۳ ۶۰": "/activate_group -100123 60",
            "افزودن مدیر ربات ۱۲۳۴": "/addadmin 1234",
            "حذف مدیر ربات ۱۲۳۴": "/removeadmin 1234",
            "آمار کاربران ربات": "/owner_stats",
            "نمایش درخواست‌های ویژه": "/viporders",
            "تأیید سفارش ویژه ۲۱": "/vipapprove 21",
            "رد سفارش ویژه ۲۱": "/vipreject 21",
            "تمدید گروه از درخواست پشتیبانی ۲۱ -۱۰۰۱۲۳ ۳۰": "/supportgroup 21 -100123 30",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(translate_persian_command(source), expected)

    def test_persian_help_contains_copyable_subscription_and_permission_commands(self):
        help_text = persian_help_text()
        for command in (
            "فعال‌سازی ۳۰",
            "ثبت اشتراک گروه شناسه‌گروه روز",
            "تمدید اعتبار کاربر شناسه روز",
            "فقط مالک اصلی",
            "فقط مدیر یا مالک همان گروه",
        ):
            self.assertIn(command, help_text)

    def test_font_styles_are_200_unique_for_arbitrary_names(self):
        for value in ("ALI", "MMD", "MASIH", "AnyName42"):
            variants = font_variants(value)
            self.assertEqual(len(variants), 200)
            self.assertEqual(len({styled for _, styled in variants}), 200)
            self.assertTrue(all(styled for _, styled in variants))
            self.assertFalse(any("قاب شماره‌دار" in name for name, _ in variants))

    def test_font_request_uses_ten_item_pages_and_user_bound_callback(self):
        bot = DummyBot()
        message = {
            "chat": {"id": 123, "type": "group"},
            "from": {"id": 456},
            "text": "فونت ALI",
        }
        self.assertTrue(handle_font_request(bot, message))
        self.assertEqual(len(bot.sent), 1)
        chat_id, first_page, kwargs = bot.sent[0]
        self.assertEqual(chat_id, 123)
        self.assertIn("صفحه <b>1/20</b>", first_page)
        self.assertIn("بعدی", kwargs["reply_markup"]["inline_keyboard"][0][0]["text"])
        callback_data = kwargs["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        callback = {
            "id": "cb-1",
            "data": callback_data,
            "from": {"id": 456},
            "message": {"message_id": 1, "chat": {"id": 123, "type": "group"}},
        }
        self.assertTrue(handle_font_callback(bot, callback))
        self.assertIn("صفحه <b>2/20</b>", bot.edited[2])

    def test_font_callback_rejects_another_user(self):
        bot = DummyBot()
        handle_font_request(bot, {
            "chat": {"id": 123, "type": "private"},
            "from": {"id": 456},
            "text": "فونت MMD",
        })
        callback_data = bot.sent[0][2]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        self.assertTrue(handle_font_callback(bot, {
            "id": "cb-2",
            "data": callback_data,
            "from": {"id": 999},
            "message": {"message_id": 1, "chat": {"id": 123, "type": "private"}},
        }))
        self.assertFalse(hasattr(bot, "edited"))

    def test_custom_welcome_renders_safe_mentions_and_group_name(self):
        rendered = _welcome_html(
            {"title": "<VIP>"},
            {"id": 456, "first_name": "ALI & Co"},
            {"welcome_text": "سلام {name} به {group} ساعت {time}"},
            {"date": datetime.now(timezone.utc).timestamp()},
        )
        self.assertIn("tg://user?id=456", rendered)
        self.assertIn("ALI &amp; Co", rendered)
        self.assertIn("&lt;VIP&gt;", rendered)
        self.assertNotIn("<VIP>", rendered)

    def test_bio_request_sends_exactly_one_persian_bio(self):
        bot = DummyBot()
        handled = handle_bio_request(
            bot,
            {"chat": {"id": 123, "type": "private"}, "from": {"id": 456}, "text": "بیو"},
        )
        self.assertTrue(handled)
        self.assertEqual(len(bot.sent), 1)
        self.assertTrue(bot.sent[0][1].strip())
        self.assertNotIn("<b>", bot.sent[0][1])

    def test_bio_length_variants_each_send_one_message(self):
        for command in ("بیو کوتاه", "بیو متوسط", "بیو بلند", "یه بیو بفرست", "بیو متوسط بده"):
            bot = DummyBot()
            self.assertTrue(handle_bio_request(
                bot,
                {"chat": {"id": 123, "type": "group"}, "from": {"id": 456}, "text": command},
            ))
            self.assertEqual(len(bot.sent), 1)
            word_count = len(bot.sent[0][1].split())
            if "متوسط" in command:
                self.assertGreaterEqual(word_count, 250)
            if "بلند" in command:
                self.assertGreaterEqual(word_count, 350)


class PanelAccessTests(unittest.TestCase):
    def test_ordinary_member_cannot_open_private_or_group_panel(self):
        import main
        bot = DummyBot()
        with patch.object(main, 'OWNER_ID', ''), patch.object(main, 'OWNER_USERNAME', ''), patch.object(main, 'is_bot_admin', return_value=False):
            self.assertFalse(main._panel_request_allowed(bot, {'id': 100, 'type': 'private'}, {'id': 456}))
            with patch.object(main, 'is_group_admin', return_value=False):
                self.assertFalse(main._panel_request_allowed(bot, {'id': -100123, 'type': 'supergroup'}, {'id': 456}))

    def test_group_admin_can_open_panel_without_bot_admin_or_subscription(self):
        import main
        bot = DummyBot()
        with patch.object(main, 'OWNER_ID', ''), patch.object(main, 'OWNER_USERNAME', ''), \
             patch.object(main, 'is_bot_admin', return_value=False), \
             patch.object(main, 'is_group_admin', return_value=True), \
             patch.object(main, '_panel_group_subscription_active', return_value=False):
            self.assertTrue(main._panel_request_allowed(bot, {'id': -100123, 'type': 'supergroup'}, {'id': 456}))

    def test_group_admin_can_open_panel_when_bot_is_not_admin_yet(self):
        import main
        bot = DummyBot()
        with patch.object(main, 'OWNER_ID', ''), patch.object(main, 'OWNER_USERNAME', ''), \
             patch.object(main, 'is_bot_admin', return_value=False), \
             patch.object(main, 'is_group_admin', return_value=True):
            self.assertTrue(main._panel_request_allowed(bot, {'id': -100123, 'type': 'supergroup'}, {'id': 456}))

    def test_group_admin_gets_group_only_panel_and_https_mini_app(self):
        import main
        chat = {'id': -100123, 'type': 'supergroup'}
        sender = {'id': 456}
        with patch.object(main, 'OWNER_ID', ''), patch.object(main, 'OWNER_USERNAME', ''), patch.object(main, 'is_bot_admin', return_value=False), patch.object(main, '_panel_request_allowed', return_value=True):
            keyboard = main._panel_home_keyboard(DummyBot(), chat, sender)
        rows = keyboard['inline_keyboard']
        callbacks = [button.get('callback_data', '') for row in rows for button in row]
        urls = [button.get('url') for row in rows for button in row if button.get('url')]
        web_apps = [button for row in rows for button in row if button.get('web_app')]
        self.assertIn('mg:group_tools', callbacks)
        self.assertIn('mg:games', callbacks)
        self.assertFalse(any(value.startswith('mg:owner') or value == 'mg:channel' for value in callbacks))
        self.assertTrue(urls and urls[0].startswith('https://'))
        self.assertFalse(web_apps, "group keyboards must use a regular URL button, not a Web App button")

    def test_mini_app_launcher_is_compatible_with_group_and_private_chats(self):
        import main
        group = main._mini_app_keyboard({"type": "supergroup"})
        private = main._mini_app_keyboard({"type": "private"})
        group_button = group["inline_keyboard"][0][0]
        private_button = private["inline_keyboard"][0][0]
        self.assertTrue(group_button.get("url", "").startswith("https://"))
        self.assertNotIn("web_app", group_button)
        self.assertEqual(private_button.get("web_app", {}).get("url"), main.MINI_APP_URL)
        self.assertNotIn("url", private_button)

    def test_bot_admin_panel_does_not_expose_owner_controls(self):
        import main
        with patch.object(main, 'OWNER_ID', ''), patch.object(main, 'OWNER_USERNAME', ''), patch.object(main, 'is_bot_admin', return_value=True):
            keyboard = main._panel_home_keyboard(DummyBot(), {'id': 100, 'type': 'private'}, {'id': 456})
        callbacks = [button.get('callback_data', '') for row in keyboard['inline_keyboard'] for button in row]
        self.assertIn('mg:owner_stats', callbacks)
        self.assertNotIn('mg:owner_access', callbacks)
        self.assertNotIn('mg:owner_admins', callbacks)

if __name__ == "__main__":
    unittest.main()
