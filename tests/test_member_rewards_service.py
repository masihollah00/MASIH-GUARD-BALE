import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import database
from member_rewards_service import handle_member_rewards_message, _member, _badges


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 1}


class MemberRewardsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch("database.DB_PATH", Path(self.temp.name) / "rewards.sqlite3")
        self.db_patch.start()
        database.init_db()
        with database.connect() as db:
            db.execute("""CREATE TABLE mg_group_members(
                chat_id TEXT NOT NULL,user_id TEXT NOT NULL,first_name TEXT DEFAULT '',
                username TEXT DEFAULT '',joined_at TEXT,last_seen TEXT NOT NULL,
                message_count INTEGER NOT NULL DEFAULT 0,last_xp_at TEXT,
                PRIMARY KEY(chat_id,user_id))""")
            db.execute(
                "INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                ("-100", "7", "Member", "2026-12-07T00:00:00+00:00", 150),
            )
        self.bot = FakeBot()

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def message(self, text, **extra):
        value = {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 7, "first_name": "Member"},
            "text": text,
        }
        value.update(extra)
        return value

    def test_badges_unlock_at_level_thresholds(self):
        self.assertEqual([b[1] for b in _badges(10)], ["تازه‌وارد فعال", "عضو پرتلاش", "ستاره گروه"])
        self.assertEqual(len(_badges(49)), 4)
        self.assertEqual(len(_badges(50)), 5)

    def test_one_reward_point_per_level(self):
        self.assertEqual(_member("-100", "7")["points"], 5)

    def test_title_purchase_spends_points_and_equips_title(self):
        self.assertTrue(handle_member_rewards_message(self.bot, self.message("خرید عنوان ستاره")))
        info = _member("-100", "7")
        self.assertEqual(info["points"], 2)
        self.assertEqual(info["title"], "ستاره")

    def test_rebuying_equipped_title_does_not_spend_points_again(self):
        self.assertTrue(handle_member_rewards_message(self.bot, self.message("خرید عنوان ستاره")))
        self.assertTrue(handle_member_rewards_message(self.bot, self.message("خرید عنوان ستاره")))
        info = _member("-100", "7")
        self.assertEqual(info["points"], 2)
        self.assertEqual(info["title"], "ستاره")
        self.assertIn("امتیازی کم نشد", self.bot.sent[-1][1])

    def test_cannot_purchase_title_without_enough_points(self):
        self.assertTrue(handle_member_rewards_message(self.bot, self.message("خرید عنوان اسطوره")))
        self.assertIn("نشان‌یار کافی نیست", self.bot.sent[-1][1])
        self.assertEqual(_member("-100", "7")["points"], 5)

    @patch("member_rewards_service.is_group_admin", return_value=True)
    def test_admin_can_gift_bonus_points_by_reply(self, _admin):
        message = self.message("اهدای نشان‌یار ۳", reply_to_message={"from": {"id": 8, "first_name": "Other"}})
        self.assertTrue(handle_member_rewards_message(self.bot, message))
        self.assertEqual(_member("-100", "8")["points"], 3)

    def test_title_purchase_is_recorded_in_member_history(self):
        self.assertTrue(handle_member_rewards_message(self.bot, self.message("خرید عنوان ستاره")))
        self.assertTrue(handle_member_rewards_message(self.bot, self.message("تاریخچه نشان‌یار من")))
        history = self.bot.sent[-1][1]
        self.assertIn("تاریخچه نشان‌یار شما", history)
        self.assertIn("خرید عنوان", history)
        self.assertIn("ستاره", history)
        self.assertIn("-3", history)
        self.assertIn("موجودی فعلی: <b>2</b>", history)
        self.assertIn("\n", history)
        self.assertNotIn(r"\n", history)

    @patch("member_rewards_service.is_group_admin", return_value=True)
    def test_admin_gift_is_recorded_for_recipient_and_scoped_to_group(self, _admin):
        message = self.message(
            "اهدای نشان‌یار ۳",
            reply_to_message={"from": {"id": 8, "first_name": "Other"}},
        )
        self.assertTrue(handle_member_rewards_message(self.bot, message))
        from member_rewards_service import _history
        history = _history("-100", "8")
        self.assertIn("هدیه نشان‌یار از مدیر", history)
        self.assertIn("+3", history)
        self.assertNotIn("هدیه نشان‌یار از مدیر", _history("-200", "8"))

    def test_profile_command_shows_badges(self):
        self.assertTrue(handle_member_rewards_message(self.bot, self.message("نشان‌های من")))
        self.assertIn("عضو پرتلاش", self.bot.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
