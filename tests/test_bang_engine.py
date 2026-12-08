import os
import tempfile
import unittest
from unittest.mock import patch
import bang_engine


class FakeBot:
    def __init__(self):
        self.sent = []
        self.answers = []
        self.edits = []
    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": len(self.sent)}
    def edit_message_text(self, chat_id, message_id, text, **kwargs):
        self.edits.append((chat_id, message_id, text, kwargs))
        return {"message_id": message_id}
    def answer_callback(self, callback_id, text=""):
        self.answers.append((callback_id, text))


class BangEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(bang_engine, "DB_PATH", os.path.join(self.tmp.name, "bang.sqlite3"))
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        self.addCleanup(self.tmp.cleanup)
        bang_engine.init_bang_db()
        self.bot = FakeBot()
        self.msg = {"chat": {"id": -123, "type": "supergroup"},
                    "from": {"id": 10, "first_name": "میزبان"}, "text": "بنگ"}
        self.trial = patch("moderation_service.ensure_group_trial", return_value=True)
        self.trial.start()
        self.addCleanup(self.trial.stop)

    def callback(self, data, uid, name="بازیکن"):
        return {"id": "cb", "data": data,
                "from": {"id": uid, "first_name": name},
                "message": {"chat": {"id": -123, "type": "supergroup"}}}

    def test_create_room_and_persist_lobby(self):
        self.assertTrue(bang_engine.handle_message(self.bot, self.msg))
        room = bang_engine._active(-123)
        self.assertIsNotNone(room)
        self.assertEqual(room["state"], "lobby")
        self.assertEqual(len(room["data"]["players"]), 1)

    def test_join_is_idempotent_and_capacity_is_enforced(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        cb = self.callback(f"bang:join:{rid}", 11)
        bang_engine.handle_callback(self.bot, cb)
        bang_engine.handle_callback(self.bot, cb)
        self.assertEqual(len(bang_engine._get(rid)["data"]["players"]), 2)
        for uid in range(12, 16):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", uid))
        self.assertEqual(len(bang_engine._get(rid)["data"]["players"]), bang_engine.MAX_PLAYERS)

    def test_only_host_can_start_and_two_players_required(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        bang_engine.handle_callback(self.bot, self.callback(f"bang:start:{rid}", 10))
        self.assertEqual(bang_engine._get(rid)["state"], "lobby")
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 11))
        with patch.object(bang_engine.random, "shuffle", side_effect=lambda values: None):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:start:{rid}", 10))
        self.assertEqual(bang_engine._get(rid)["state"], "active")

    def test_turn_based_shield_and_charge_actions(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 11))
        with patch.object(bang_engine.random, "shuffle", side_effect=lambda values: None):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:start:{rid}", 10))
        bang_engine.handle_callback(self.bot, self.callback(f"bang:act:{rid}:shield", 10))
        saved = bang_engine._get(rid)
        self.assertEqual(saved["data"]["players"][0]["shield"], 30)
        self.assertEqual(saved["data"]["players"][0]["energy"], 2)
        bang_engine.handle_callback(self.bot, self.callback(f"bang:act:{rid}:charge", 11))
        saved = bang_engine._get(rid)
        self.assertEqual(saved["data"]["players"][1]["energy"], 5)

    def test_energy_pulse_can_finish_match_and_records_profiles(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 11))
        with patch.object(bang_engine.random, "shuffle", side_effect=lambda values: None):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:start:{rid}", 10))
        saved = bang_engine._get(rid)
        saved["data"]["players"][1]["hp"] = 25
        bang_engine._save(saved)
        bang_engine.handle_callback(self.bot, self.callback(f"bang:target:{rid}:11", 10))
        finished = bang_engine._get(rid)
        self.assertEqual(finished["state"], "finished")
        self.assertEqual(finished["data"]["winner_id"], "10")
        with bang_engine._db() as con:
            rows = con.execute("SELECT user_id,played,wins,losses,xp FROM mg_bang_profiles ORDER BY user_id").fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["wins"], 1)
        self.assertEqual(rows[1]["losses"], 1)

    def test_non_current_player_cannot_act(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 11))
        with patch.object(bang_engine.random, "shuffle", side_effect=lambda values: None):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:start:{rid}", 10))
        bang_engine.handle_callback(self.bot, self.callback(f"bang:act:{rid}:shield", 11))
        saved = bang_engine._get(rid)
        self.assertEqual(saved["data"]["players"][1]["shield"], 0)
        self.assertEqual(saved["data"]["players"][1]["energy"], 3)


    def test_lobby_updates_reuse_the_original_message(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        self.assertEqual(len(self.bot.sent), 1)
        self.assertTrue(room["data"].get("message_id"))
        self.assertIsInstance(room["data"]["message_id"], int)
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 11))
        self.assertEqual(len(self.bot.sent), 1)
        self.assertEqual(len(self.bot.edits), 1)
        self.assertEqual(self.bot.edits[0][1], room["data"]["message_id"])

    def test_finish_is_idempotent_and_profiles_are_not_double_counted(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        bang_engine._finish(room, "10")
        bang_engine._finish(room, "10")
        with bang_engine._db() as con:
            results = con.execute("SELECT COUNT(*) AS n FROM mg_bang_results").fetchone()["n"]
            profile = con.execute("SELECT played FROM mg_bang_profiles WHERE user_id='10'").fetchone()
        self.assertEqual(results, 1)
        self.assertEqual(profile["played"], 1)

    def test_callback_from_another_chat_cannot_change_room(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        callback = self.callback(f"bang:join:{rid}", 11)
        callback["message"]["chat"]["id"] = -999
        bang_engine.handle_callback(self.bot, callback)
        self.assertEqual(len(bang_engine._get(rid)["data"]["players"]), 1)
        self.assertIn("گفت‌وگوی دیگری", self.bot.answers[-1][1])

    def test_daily_mission_reward_is_claimed_only_once(self):
        bang_engine.create_room(self.bot, self.msg)
        bang_engine._finish(bang_engine._active(-123), "10")
        with bang_engine._db() as con:
            con.execute("""UPDATE mg_bang_daily SET shields=2,pulses=1
                           WHERE user_id='10' AND mission_date=?""", (bang_engine._mission_date(),))
        self.assertTrue(bang_engine._claim_daily("10"))
        self.assertFalse(bang_engine._claim_daily("10"))
        with bang_engine._db() as con:
            row=con.execute("SELECT xp FROM mg_bang_profiles WHERE user_id='10'").fetchone()
        self.assertEqual(row["xp"],130)

    def test_clan_creation_and_membership_are_unique(self):
        ok, message=bang_engine._create_clan("10","ستاره‌ها")
        self.assertTrue(ok)
        with bang_engine._db() as con:
            clan_id=con.execute("SELECT clan_id FROM mg_bang_clans WHERE name=?",("ستاره‌ها",)).fetchone()["clan_id"]
        self.assertFalse(bang_engine._create_clan("11","ستاره‌ها")[0])
        self.assertTrue(bang_engine._join_clan("11",clan_id)[0])
        self.assertFalse(bang_engine._join_clan("11",clan_id)[0])
        self.assertIn("ستاره‌ها",bang_engine._clan_text("11"))

    def test_achievements_are_displayed(self):
        bang_engine.create_room(self.bot, self.msg)
        bang_engine._finish(bang_engine._active(-123), "10")
        self.assertIn("اولین مسابقه",bang_engine._achievement_text("10"))
        self.assertIn("اولین پیروزی",bang_engine._achievement_text("10"))

    def test_bang_guide_and_leaderboard_commands(self):
        guide = dict(self.msg, text="راهنمای بنگ")
        self.assertTrue(bang_engine.handle_message(self.bot, guide))
        self.assertIn("راهنمای BANG", self.bot.sent[-1][1])
        ranks = dict(self.msg, text="رتبه بنگ")
        self.assertTrue(bang_engine.handle_message(self.bot, ranks))
        self.assertIn("رتبه‌بندی BANG", self.bot.sent[-1][1])

    def test_bang_status_command_handles_missing_room(self):
        status = dict(self.msg, text="وضعیت بنگ")
        self.assertTrue(bang_engine.handle_message(self.bot, status))
        self.assertIn("اتاق BANG فعالی وجود ندارد", self.bot.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
