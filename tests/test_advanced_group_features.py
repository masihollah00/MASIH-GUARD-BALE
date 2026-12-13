import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import database
from advanced_group_features import (
    add_alias, alias_limit, create_daily_report_card,
    group_vip_active, handle_alias_admin_command, handle_vip_analytics_command, record_message_event, remove_alias,
    resolve_custom_alias, _report_metrics, _top_chatters, _dashboard_data,
)


class AdvancedGroupFeatureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path_patch = patch("database.DB_PATH", Path(self.temp.name) / "test.sqlite3")
        self.db_path_patch.start()
        database.init_db()
        database.set_group_settings("-100", {"welcome_enabled": True})

    def tearDown(self):
        self.db_path_patch.stop()
        self.temp.cleanup()

    def test_vip_weekly_analytics_sends_observed_counts_and_escaped_names(self):
        future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        with database.connect() as db:
            db.execute("UPDATE groups SET access_until=? WHERE chat_id=?", (future, "-100"))
        class FakeBot:
            def __init__(self):
                self.sent = []
            def send_message(self, chat_id, text, **kwargs):
                self.sent.append((chat_id, text, kwargs))
        bot = FakeBot()
        message = {"chat": {"id": -100, "type": "supergroup", "title": "<Group>"},
                   "from": {"id": 55}, "text": "گزارش هفتگی گروه"}
        with patch("moderation_service.is_group_admin", return_value=True), \
             patch("advanced_group_features._report_metrics", return_value=(25, 4, [0] * 24)), \
             patch("advanced_group_features._top_chatters", return_value=[
                 {"name": "<عضو>", "messages": 12, "user_id": "9"}
             ]):
            self.assertTrue(handle_vip_analytics_command(bot, message))
        self.assertIn("&lt;Group&gt;", bot.sent[0][1])
        self.assertIn("&lt;عضو&gt;", bot.sent[0][1])
        self.assertIn("۲۵", bot.sent[0][1].translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")))

    def test_free_group_cannot_use_vip_analytics(self):
        class FakeBot:
            def __init__(self):
                self.sent = []
            def send_message(self, chat_id, text, **kwargs):
                self.sent.append((chat_id, text, kwargs))
        bot = FakeBot()
        message = {"chat": {"id": -100, "type": "supergroup"}, "from": {"id": 55},
                   "text": "گزارش ماهانه گروه"}
        with patch("moderation_service.is_group_admin", return_value=True):
            self.assertTrue(handle_vip_analytics_command(bot, message))
        self.assertIn("اشتراک فعال VIP", bot.sent[0][1])

    def test_free_group_has_one_total_alias_not_one_per_command(self):
        self.assertEqual(alias_limit("-100"), 1)
        self.assertTrue(add_alias("-100", "ban", "پاکش‌کن")[0])
        ok, message = add_alias("-100", "mute", "ساکتش‌کن")
        self.assertFalse(ok)
        self.assertIn("در مجموع", message)
        self.assertEqual(resolve_custom_alias("-100", "پاکش‌کن"), "ban")

    def test_vip_group_has_five_aliases_and_loyal_group_has_eight(self):
        future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        with database.connect() as db:
            db.execute("UPDATE groups SET access_until=? WHERE chat_id=?", (future, "-100"))
        self.assertTrue(group_vip_active("-100"))
        self.assertEqual(alias_limit("-100"), 5)
        for index in range(5):
            self.assertTrue(add_alias("-100", "ban", f"حذف{index}")[0])
        self.assertFalse(add_alias("-100", "mute", "ساکتش‌کن")[0])
        with database.connect() as db:
            db.execute("UPDATE groups SET vip_renewals=3 WHERE chat_id=?", ("-100",))
        self.assertEqual(alias_limit("-100"), 8)
        self.assertTrue(add_alias("-100", "mute", "ساکتش‌کن")[0])

    def test_admin_can_add_custom_command_with_multiword_command_name(self):
        class FakeBot:
            def __init__(self):
                self.sent = []
            def send_message(self, chat_id, text, **kwargs):
                self.sent.append((chat_id, text, kwargs))
        bot = FakeBot()
        message = {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 55},
            "text": "افزودن نام رفع سکوت آزادش‌کن",
        }
        with patch("moderation_service.is_group_admin", return_value=True):
            self.assertTrue(handle_alias_admin_command(bot, message))
        self.assertEqual(resolve_custom_alias("-100", "آزادش‌کن"), "unmute")
        self.assertIn("ذخیره شد", bot.sent[0][1])

    def test_alias_remove_keeps_original_command_unaffected(self):
        self.assertTrue(add_alias("-100", "unmute", "آزادش‌کن")[0])
        self.assertEqual(resolve_custom_alias("-100", "آزادش‌کن"), "unmute")
        self.assertTrue(remove_alias("-100", "unmute", "آزادش‌کن")[0])
        self.assertIsNone(resolve_custom_alias("-100", "آزادش‌کن"))

    def test_message_event_is_deduplicated_by_chat_and_message_id(self):
        message = {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 55, "is_bot": False},
            "message_id": 700,
            "date": int(datetime.now(timezone.utc).timestamp()),
        }
        self.assertTrue(record_message_event(message))
        self.assertFalse(record_message_event(message))
        now = datetime.now(timezone.utc)
        start = now - timedelta(minutes=5)
        messages, active, hourly = _report_metrics("-100", start, now + timedelta(seconds=1))
        self.assertEqual(messages, 1)
        self.assertEqual(active, 1)
        self.assertEqual(sum(hourly), 1)

    def test_top_chatters_are_ranked_within_the_exact_report_window(self):
        now = datetime.now(timezone.utc)
        start = now - timedelta(minutes=10)
        end = now + timedelta(minutes=1)
        for user_id, count in (("11", 3), ("22", 2), ("33", 1)):
            for index in range(count):
                record_message_event({
                    "chat": {"id": -100, "type": "supergroup"},
                    "from": {"id": int(user_id), "is_bot": False},
                    "message_id": int(user_id) * 100 + index,
                    "date": (now - timedelta(minutes=5) + timedelta(seconds=index)).timestamp(),
                })
        with database.connect() as db:
            db.executemany(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,username,last_seen,message_count) VALUES(?,?,?,?,?,?)",
                [
                    ("-100", "11", "کاربر اول", "first", now.isoformat(), 3),
                    ("-100", "22", "کاربر دوم", "second", now.isoformat(), 2),
                    ("-100", "33", "کاربر سوم", "third", now.isoformat(), 1),
                ],
            )
        result = _top_chatters("-100", start, end, limit=3)
        self.assertEqual([item["user_id"] for item in result], ["11", "22", "33"])
        self.assertEqual([item["messages"] for item in result], [3, 2, 1])
        self.assertEqual(result[0]["name"], "کاربر اول")

    def test_dashboard_metrics_are_isolated_per_group(self):
        now = datetime.now(timezone.utc)
        event_time = now - timedelta(seconds=2)
        end = now + timedelta(seconds=2)
        start = now - timedelta(hours=24)
        for chat_id, user_id, message_id in [(-100, 11, 1), (-200, 22, 2), (-100, 33, 3)]:
            record_message_event({
                "chat": {"id": chat_id, "type": "supergroup"},
                "from": {"id": user_id, "first_name": f"member-{user_id}"},
                "message_id": message_id,
                "date": event_time.timestamp(),
            })
        first = _dashboard_data(-100, start, end, start - timedelta(hours=24))
        second = _dashboard_data(-200, start, end, start - timedelta(hours=24))
        self.assertEqual(first["messages"], 2)
        self.assertEqual(first["active"], 2)
        self.assertEqual(second["messages"], 1)
        self.assertEqual(second["active"], 1)

    def test_report_card_is_real_png_and_contains_requested_dimensions(self):
        path = create_daily_report_card("گروه آزمایشی", "1405/09/12", 12, 4, [0] * 23 + [12])
        try:
            from PIL import Image
            with Image.open(path) as image:
                self.assertEqual(image.format, "PNG")
                self.assertEqual(image.size, (1024, 1536))
        finally:
            Path(path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
