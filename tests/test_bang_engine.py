import os
import tempfile
import unittest
from unittest.mock import patch
import bang_engine
import game_hub_service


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
        self.hub_db_patch = patch.object(game_hub_service, "DB_PATH", os.path.join(self.tmp.name, "bang.sqlite3"))
        self.hub_db_patch.start()
        self.addCleanup(self.hub_db_patch.stop)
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

    def test_tournament_history_uses_real_line_breaks_and_escapes_champion(self):
        with bang_engine._db() as con:
            con.execute(
                "INSERT INTO mg_bang_tournaments "
                "(tournament_id,chat_id,host_id,status,data_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                ("BANG-CUP-01", "-123", "10", "finished",
                 __import__("json").dumps({"champion": {"name": "<قهرمان>"}}),
                 1, 2),
            )
        rendered = bang_engine._tournament_history_text(-123)
        self.assertIn("\n", rendered)
        self.assertNotIn(r"\n", rendered)
        self.assertIn("&lt;قهرمان&gt;", rendered)
        self.assertIn("پایان‌یافته", rendered)
    def test_replayed_quick_bang_message_does_not_duplicate_event_or_scores(self):
        message = dict(self.msg, message_id=9876)
        for uid in (10, 11, 12, 13):
            bang_engine.observe_group_user({
                "chat": self.msg["chat"],
                "from": {"id": uid, "first_name": f"بازیکن{uid}"},
            })
        selected = [("10", "بازیکن10"), ("11", "بازیکن11"),
                    ("12", "بازیکن12"), ("13", "بازیکن13")]
        with patch.object(bang_engine.random, "sample", return_value=selected):
            self.assertTrue(bang_engine.handle_message(self.bot, message))
            first_message_count = len(self.bot.sent)
            with bang_engine._db() as con:
                first_scores = [tuple(row) for row in con.execute(
                    "SELECT user_id,score FROM mg_bang_quick_scores "
                    "WHERE chat_id='-123' ORDER BY user_id")]
                first_events = con.execute(
                    "SELECT COUNT(*) FROM mg_bang_quick_events "
                    "WHERE chat_id='-123'").fetchone()[0]
            self.assertTrue(bang_engine.handle_message(self.bot, message))
        with bang_engine._db() as con:
            second_scores = [tuple(row) for row in con.execute(
                "SELECT user_id,score FROM mg_bang_quick_scores "
                "WHERE chat_id='-123' ORDER BY user_id")]
            second_events = con.execute(
                "SELECT COUNT(*) FROM mg_bang_quick_events "
                "WHERE chat_id='-123'").fetchone()[0]
        self.assertEqual(second_scores, first_scores)
        self.assertEqual(second_events, first_events)
        self.assertEqual(first_events, 1)
        self.assertEqual(len(self.bot.sent), first_message_count)

    def test_plain_bang_is_instant_text_only_and_uses_four_random_group_members(self):
        for uid in (10, 11, 12, 13):
            bang_engine.observe_group_user({
                "chat": self.msg["chat"],
                "from": {"id": uid, "first_name": f"بازیکن{uid}"},
            })
        with patch.object(bang_engine.random, "sample",
                          return_value=[("10", "بازیکن10"), ("11", "بازیکن11"),
                                        ("12", "بازیکن12"), ("13", "بازیکن13")]):
            self.assertTrue(bang_engine.handle_message(self.bot, self.msg))
        self.assertIsNone(bang_engine._active(-123))
        self.assertEqual(len(self.bot.sent), 1)
        self.assertNotIn("reply_markup", self.bot.sent[0][2])
        with bang_engine._db() as con:
            scores = {row["user_id"]: row["score"] for row in con.execute(
                "SELECT user_id,score FROM mg_bang_quick_scores WHERE chat_id='-123'")}
        self.assertEqual(scores, {"10": -2, "11": -2, "12": 2, "13": 2})

    def test_reply_bang_is_a_two_person_duel_and_does_not_open_a_panel(self):
        msg = dict(self.msg)
        msg["reply_to_message"] = {"from": {"id": 11, "first_name": "هدف"}}
        with patch.object(bang_engine.random, "choice", return_value=("10", "میزبان")):
            self.assertTrue(bang_engine.handle_message(self.bot, msg))
        self.assertIsNone(bang_engine._active(-123))
        self.assertEqual(len(self.bot.sent), 1)
        self.assertNotIn("reply_markup", self.bot.sent[0][2])
        self.assertIn("دوئل ریپلای", self.bot.sent[0][1])
        with bang_engine._db() as con:
            scores = {row["user_id"]: row["score"] for row in con.execute(
                "SELECT user_id,score FROM mg_bang_quick_scores WHERE chat_id='-123'")}
        self.assertEqual(scores, {"10": -2, "11": 2})

    def test_quick_bang_persists_audit_reason_and_score_before_after(self):
        for uid in (10, 11, 12, 13):
            bang_engine.observe_group_user({"chat": self.msg["chat"],
                "from": {"id": uid, "first_name": f"بازیکن{uid}"}})
        with patch.object(bang_engine.random, "sample", return_value=[
            ("10", "بازیکن10"), ("11", "بازیکن11"), ("12", "بازیکن12"), ("13", "بازیکن13")]):
            bang_engine.handle_message(self.bot, self.msg)
        with bang_engine._db() as con:
            row = con.execute("SELECT event_id,reason,details_json FROM mg_bang_quick_events").fetchone()
        details = __import__("json").loads(row["details_json"])
        self.assertTrue(row["reason"])
        self.assertEqual(len(details["participants"]), 4)
        self.assertTrue(all(p["after"] - p["before"] == p["delta"] for p in details["participants"]))
        self.assertIn(f"BANG-{row['event_id']:06d}", self.bot.sent[-1][1])
        self.assertIn("منطق نتیجه", self.bot.sent[-1][1])

    def test_quick_bang_history_and_leaderboard_are_group_scoped(self):
        for uid in (10, 11, 12, 13):
            bang_engine.observe_group_user({"chat": self.msg["chat"],
                "from": {"id": uid, "first_name": f"بازیکن{uid}"}})
        with patch.object(bang_engine.random, "sample", return_value=[
            ("10", "بازیکن10"), ("11", "بازیکن11"), ("12", "بازیکن12"), ("13", "بازیکن13")]):
            bang_engine.handle_message(self.bot, self.msg)
        self.assertIn("BANG-", bang_engine._quick_bang_history_text(-123))
        self.assertIn("بازیکن12", bang_engine._quick_bang_leaderboard_text(-123))
        self.assertNotIn("بازیکن12", bang_engine._quick_bang_leaderboard_text(-999))
        self.assertTrue(bang_engine.handle_message(self.bot, dict(self.msg, text="تاریخچه بنگ گروه")))
        self.assertIn("تاریخچه BANG", self.bot.sent[-1][1])

    def test_daily_report_summarizes_only_current_group_events(self):
        for uid in (10, 11, 12, 13):
            bang_engine.observe_group_user({"chat": self.msg["chat"],
                "from": {"id": uid, "first_name": f"بازیکن{uid}"}})
        with patch.object(bang_engine.random, "sample", return_value=[
            ("10", "بازیکن10"), ("11", "بازیکن11"),
            ("12", "بازیکن12"), ("13", "بازیکن13")]):
            bang_engine.handle_message(self.bot, self.msg)
        report = bang_engine._quick_bang_daily_report_text(-123)
        self.assertIn("\n", report)
        self.assertNotIn(r"\n", report)
        self.assertIn("گزارش روزانه BANG", report)
        self.assertIn("تعداد رویدادها: <b>1</b>", report)
        self.assertIn("شرکت‌کنندگان یکتا: <b>4</b>", report)
        self.assertIn("مجموع امتیازهای کسب‌شده: <b>4</b>", report)
        self.assertIn("مجموع امتیازهای ازدست‌رفته: <b>4</b>", report)
        self.assertIn("تغییر خالص امتیازها: <b>+0</b>", report)
        self.assertIn("امروز هنوز رویدادی ثبت نشده است", 
                      bang_engine._quick_bang_daily_report_text(-999))
        self.assertTrue(bang_engine.handle_message(
            self.bot, dict(self.msg, text="گزارش روزانه بنگ")))
        self.assertIn("گزارش روزانه BANG", self.bot.sent[-1][1])

    def test_weekly_report_aggregates_group_events_and_daily_counts(self):
        for uid in (10, 11, 12, 13):
            bang_engine.observe_group_user({"chat": self.msg["chat"],
                "from": {"id": uid, "first_name": f"بازیکن{uid}"}})
        with patch.object(bang_engine.random, "sample", return_value=[
            ("10", "بازیکن10"), ("11", "بازیکن11"),
            ("12", "بازیکن12"), ("13", "بازیکن13")]):
            bang_engine.handle_message(self.bot, self.msg)
        report = bang_engine._quick_bang_weekly_report_text(-123)
        self.assertIn("\n", report)
        self.assertNotIn(r"\n", report)
        self.assertIn("گزارش هفتگی BANG", report)
        self.assertIn("مجموع رویدادها: <b>1</b>", report)
        self.assertIn("بازیکنان فعال یکتا: <b>4</b>", report)
        self.assertIn("امتیازهای کسب‌شده: <b>4</b>", report)
        self.assertIn("امتیازهای ازدست‌رفته: <b>4</b>", report)
        self.assertIn("توزیع رویدادها در روزهای هفته", report)
        self.assertIn("دوشنبه: <b>", report)
        self.assertIn("یکشنبه: <b>", report)
        self.assertIn("در این هفته هنوز رویدادی ثبت نشده است",
                      bang_engine._quick_bang_weekly_report_text(-999))
        self.assertTrue(bang_engine.handle_message(
            self.bot, dict(self.msg, text="گزارش هفتگی بنگ")))
        self.assertIn("گزارش هفتگی BANG", self.bot.sent[-1][1])

    def test_achievement_report_uses_real_line_breaks(self):
        rendered = bang_engine._quick_bang_achievement_text(-123, 10)
        self.assertIn("\n", rendered)
        self.assertNotIn(r"\n", rendered)
        self.assertIn("افتخارات و رکوردهای BANG", rendered)

    def test_quick_bang_period_leaderboards_and_personal_stats(self):
        for uid in (10, 11, 12, 13):
            bang_engine.observe_group_user({"chat": self.msg["chat"],
                "from": {"id": uid, "first_name": f"بازیکن{uid}"}})
        with patch.object(bang_engine.random, "sample", return_value=[
            ("10", "بازیکن10"), ("11", "بازیکن11"), ("12", "بازیکن12"), ("13", "بازیکن13")]):
            bang_engine.handle_message(self.bot, self.msg)
        daily = bang_engine._quick_bang_period_leaderboard_text(-123, "daily")
        weekly = bang_engine._quick_bang_period_leaderboard_text(-123, "weekly")
        monthly = bang_engine._quick_bang_period_leaderboard_text(-123, "monthly")
        stats = bang_engine._quick_bang_player_stats_text(-123, 12)
        self.assertIn("روزانه", daily)
        self.assertIn("هفتگی", weekly)
        self.assertIn("ماهانه", monthly)
        self.assertIn("بازیکن12", stats)
        self.assertIn("مجموع تغییر امتیاز", stats)
        self.assertTrue(bang_engine.handle_message(self.bot, dict(self.msg, text="آمار شلیک من")))
        self.assertIn("پرونده آماری", self.bot.sent[-1][1])

    def test_quick_bang_achievements_and_streaks_are_derived_from_events(self):
        for uid in (10, 11, 12, 13):
            bang_engine.observe_group_user({"chat": self.msg["chat"],
                "from": {"id": uid, "first_name": f"بازیکن{uid}"}})
        # Player 10 receives three consecutive wins, then a loss.
        samples = [
            [("11", "بازیکن11"), ("12", "بازیکن12"), ("13", "بازیکن13"), ("10", "بازیکن10")],
            [("11", "بازیکن11"), ("12", "بازیکن12"), ("13", "بازیکن13"), ("10", "بازیکن10")],
            [("11", "بازیکن11"), ("12", "بازیکن12"), ("13", "بازیکن13"), ("10", "بازیکن10")],
            [("10", "بازیکن10"), ("11", "بازیکن11"), ("12", "بازیکن12"), ("13", "بازیکن13")],
        ]
        for idx, selected in enumerate(samples):
            if idx:
                with bang_engine._db() as con:
                    con.execute("DELETE FROM mg_bang_quick_cooldowns WHERE user_id='10'")
            with patch.object(bang_engine.random, "sample", return_value=selected):
                bang_engine.handle_message(self.bot, self.msg)
        record = bang_engine._quick_bang_player_record(-123, 10)
        self.assertEqual(record["played"], 4)
        self.assertEqual(record["best_win_streak"], 3)
        self.assertEqual(record["current_streak"], 0)
        self.assertIn("شروع مسیر", [badge[1] for badge in record["badges"]])
        self.assertTrue(bang_engine.handle_message(self.bot, dict(self.msg, text="افتخارات شلیک من")))
        self.assertIn("بهترین زنجیره برد", self.bot.sent[-1][1])

    def test_quick_bang_cooldown_is_five_minutes_per_user(self):
        msg = dict(self.msg)
        msg["reply_to_message"] = {"from": {"id": 11, "first_name": "هدف"}}
        with patch.object(bang_engine.random, "choice", return_value=("11", "هدف")):
            bang_engine.handle_message(self.bot, msg)
            bang_engine.handle_message(self.bot, msg)
        self.assertEqual(len(self.bot.sent), 2)
        self.assertIn("زمان شلیک بعدی", self.bot.sent[1][1])
        with bang_engine._db() as con:
            events = con.execute("SELECT COUNT(*) FROM mg_bang_quick_events").fetchone()[0]
        self.assertEqual(events, 1)

    def test_free_shot_requires_four_known_group_members_without_consuming_cooldown(self):
        self.assertTrue(bang_engine.handle_message(self.bot, self.msg))
        self.assertIn("حداقل ۴ عضو", self.bot.sent[-1][1])
        with bang_engine._db() as con:
            cooldowns = con.execute("SELECT COUNT(*) FROM mg_bang_quick_cooldowns").fetchone()[0]
        self.assertEqual(cooldowns, 0)

    def test_create_room_and_persist_lobby(self):
        self.assertTrue(bang_engine.handle_message(self.bot, dict(self.msg, text="شروع بنگ")))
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

    def test_only_host_can_start_and_three_players_required(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        bang_engine.handle_callback(self.bot, self.callback(f"bang:start:{rid}", 10))
        self.assertEqual(bang_engine._get(rid)["state"], "lobby")
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 11))
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 12, "بازیکن سوم"))
        with patch.object(bang_engine.random, "shuffle", side_effect=lambda values: None):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:start:{rid}", 10))
        self.assertEqual(bang_engine._get(rid)["state"], "active")

    def test_turn_based_shield_and_charge_actions(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 11))
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 12, "بازیکن سوم"))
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
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 12, "بازیکن سوم"))
        with patch.object(bang_engine.random, "shuffle", side_effect=lambda values: None):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:start:{rid}", 10))
        saved = bang_engine._get(rid)
        saved["data"]["players"][1]["hp"] = 25
        saved["data"]["players"][2]["hp"] = 0
        bang_engine._save(saved)
        bang_engine.handle_callback(self.bot, self.callback(f"bang:target:{rid}:11", 10))
        finished = bang_engine._get(rid)
        self.assertEqual(finished["state"], "finished")
        self.assertEqual(finished["data"]["winner_id"], "10")
        with bang_engine._db() as con:
            rows = con.execute("SELECT user_id,played,wins,losses,xp FROM mg_bang_profiles ORDER BY user_id").fetchall()
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["wins"], 1)
        self.assertEqual(rows[1]["losses"], 1)

    def test_non_current_player_cannot_act(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 11))
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 12, "بازیکن سوم"))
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

    def test_clan_names_with_common_letters_are_accepted_and_owner_leaves_safely(self):
        ok, _ = bang_engine._create_clan("10", "Arena")
        self.assertTrue(ok)
        with bang_engine._db() as con:
            clan_id = con.execute("SELECT clan_id FROM mg_bang_clans WHERE name='Arena'").fetchone()["clan_id"]
        self.assertTrue(bang_engine._join_clan("11", clan_id)[0])
        self.assertTrue(bang_engine._leave_clan("10")[0])
        with bang_engine._db() as con:
            owner = con.execute("SELECT owner_id FROM mg_bang_clans WHERE clan_id=?", (clan_id,)).fetchone()["owner_id"]
        self.assertEqual(owner, "11")
        self.assertTrue(bang_engine._leave_clan("11")[0])
        with bang_engine._db() as con:
            self.assertIsNone(con.execute("SELECT clan_id FROM mg_bang_clans WHERE clan_id=?", (clan_id,)).fetchone())

    def test_profile_and_history_show_real_match_data(self):
        bang_engine.create_room(self.bot, self.msg)
        bang_engine._finish(bang_engine._active(-123), "10")
        self.assertIn("پروفایل رقابتی", bang_engine._profile_text("10"))
        self.assertIn("رتبه کلی", bang_engine._profile_text("10"))
        self.assertIn("برد", bang_engine._history_text("10"))
        self.assertIn("برد", bang_engine._history_text("10"))

    def test_host_can_create_a_rematch_from_finished_room(self):
        bang_engine.create_room(self.bot, self.msg)
        old = bang_engine._active(-123)
        bang_engine._finish(old, "10")
        callback = self.callback(f"bang:rematch:{old['room_id']}", 10)
        bang_engine.handle_callback(self.bot, callback)
        new = bang_engine._active(-123)
        self.assertIsNotNone(new)
        self.assertNotEqual(new["room_id"], old["room_id"])
        self.assertEqual(new["state"], "lobby")
        self.assertEqual(len(new["data"]["players"]), 1)

    def test_non_host_cannot_create_rematch(self):
        bang_engine.create_room(self.bot, self.msg)
        old = bang_engine._active(-123)
        bang_engine._finish(old, "10")
        callback = self.callback(f"bang:rematch:{old['room_id']}", 11)
        bang_engine.handle_callback(self.bot, callback)
        self.assertIsNone(bang_engine._active(-123))
        self.assertIn("فقط میزبان", self.bot.answers[-1][1])

    def test_repair_is_limited_to_once_and_costs_three_energy(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 11))
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 12, "بازیکن سوم"))
        with patch.object(bang_engine.random, "shuffle", side_effect=lambda values: None):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:start:{rid}", 10))
        room = bang_engine._get(rid)
        player = next(p for p in room["data"]["players"] if p["id"] == "10")
        player["hp"] = 60
        player["energy"] = 3
        room["data"]["turn"] = room["data"]["players"].index(player)
        bang_engine._save(room)
        bang_engine.handle_callback(self.bot, self.callback(f"bang:act:{rid}:repair", 10))
        saved = bang_engine._get(rid)
        player = next(p for p in saved["data"]["players"] if p["id"] == "10")
        self.assertEqual(player["hp"], 90)
        self.assertEqual(player["energy"], 0)
        self.assertTrue(player["repair_used"])

    def test_overload_pierces_shield_and_is_once_per_match(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        rid = room["room_id"]
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 11))
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{rid}", 12, "بازیکن سوم"))
        with patch.object(bang_engine.random, "shuffle", side_effect=lambda values: None):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:start:{rid}", 10))
        room = bang_engine._get(rid)
        attacker = next(p for p in room["data"]["players"] if p["id"] == "10")
        target = next(p for p in room["data"]["players"] if p["id"] == "11")
        room["data"]["turn"] = room["data"]["players"].index(attacker)
        attacker["energy"] = 3
        target["shield"] = 30
        bang_engine._save(room)
        bang_engine.handle_callback(self.bot, self.callback(f"bang:target:{rid}:11:overload", 10))
        saved = bang_engine._get(rid)
        target = next(p for p in saved["data"]["players"] if p["id"] == "11")
        attacker = next(p for p in saved["data"]["players"] if p["id"] == "10")
        self.assertEqual(target["shield"], 0)
        self.assertEqual(target["hp"], 75)
        self.assertEqual(attacker["energy"], 0)
        self.assertTrue(attacker["overload_used"])

    def test_completed_bang_match_syncs_once_to_global_game_hub(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{room['room_id']}", 11))
        bang_engine._finish(bang_engine._get(room["room_id"]), "10")
        bang_engine._finish(bang_engine._get(room["room_id"]), "10")
        self.assertIn("برد: 1", game_hub_service.profile_text("10"))
        self.assertIn("باخت: 1", game_hub_service.profile_text("11"))
        self.assertIn("BANG", game_hub_service.leaderboard_text(game="bang"))

    def test_monthly_league_ranks_completed_matches(self):
        bang_engine.create_room(self.bot, self.msg)
        room = bang_engine._active(-123)
        bang_engine.handle_callback(self.bot, self.callback(f"bang:join:{room['room_id']}", 11))
        bang_engine._finish(bang_engine._get(room["room_id"]), "10")
        league = bang_engine._season_leaderboard_text()
        self.assertIn("لیگ ماهانه BANG", league)
        self.assertIn("میزبان", league)
        self.assertIn("3 امتیاز", league)

    def test_clan_leaderboard_uses_member_wins_not_only_size(self):
        bang_engine._create_clan("10", "قهرمانان")
        with bang_engine._db() as con:
            clan_id = con.execute("SELECT clan_id FROM mg_bang_clans WHERE name='قهرمانان'").fetchone()["clan_id"]
        bang_engine._profile("10", "میزبان", played=4, wins=3, xp=400)
        self.assertIn("3 برد تیمی", bang_engine._clan_text("10"))

    def test_bang_guide_and_leaderboard_commands(self):
        guide = dict(self.msg, text="راهنمای بنگ")
        self.assertTrue(bang_engine.handle_message(self.bot, guide))
        guide_text = self.bot.sent[-1][1]
        self.assertIn("راهنمای کامل MASIH BANG", guide_text)
        self.assertIn("گزارش روزانه بنگ", guide_text)
        self.assertIn("گزارش هفتگی بنگ", guide_text)
        self.assertIn("تورنمنت بنگ", guide_text)
        self.assertIn("\n", guide_text)
        self.assertNotIn(r"\n", guide_text)
        ranks = dict(self.msg, text="رتبه بنگ")
        self.assertTrue(bang_engine.handle_message(self.bot, ranks))
        self.assertIn("رتبه‌بندی BANG", self.bot.sent[-1][1])

    def test_bang_status_command_handles_missing_room(self):
        status = dict(self.msg, text="وضعیت بنگ")
        self.assertTrue(bang_engine.handle_message(self.bot, status))
        self.assertIn("اتاق BANG فعالی وجود ندارد", self.bot.sent[-1][1])


    def test_tournament_registration_and_host_only_start(self):
        bang_engine.create_tournament(self.bot, dict(self.msg, text="تورنمنت بنگ"))
        tournament = bang_engine._tournament_active(-123)
        self.assertIsNotNone(tournament)
        tid = tournament["tournament_id"]
        bang_engine.handle_callback(self.bot, self.callback(f"bang:tourney:join:{tid}", 11, "بازیکن۲"))
        bang_engine.handle_callback(self.bot, self.callback(f"bang:tourney:join:{tid}", 11, "بازیکن۲"))
        self.assertEqual(len(bang_engine._tournament_get(tid)["data"]["players"]), 2)
        bang_engine.handle_callback(self.bot, self.callback(f"bang:tourney:start:{tid}", 11))
        self.assertEqual(bang_engine._tournament_get(tid)["status"], "registration")
        for uid in (12, 13):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:tourney:join:{tid}", uid))
        bang_engine.handle_callback(self.bot, self.callback(f"bang:tourney:start:{tid}", 10))
        self.assertEqual(bang_engine._tournament_get(tid)["status"], "running")
        self.assertIsNotNone(bang_engine._active(-123))

    def test_tournament_knockout_bracket_advances_to_champion(self):
        bang_engine.create_tournament(self.bot, dict(self.msg, text="تورنمنت بنگ"))
        tournament = bang_engine._tournament_active(-123)
        tid = tournament["tournament_id"]
        for uid in (11, 12, 13, 14):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:tourney:join:{tid}", uid, f"بازیکن{uid}"))
        with patch.object(bang_engine.random, "shuffle", side_effect=lambda values: None):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:tourney:start:{tid}", 10))
            for _ in range(10):
                room = bang_engine._active(-123)
                if not room:
                    break
                winner = room["data"]["players"][0]["id"]
                bang_engine._finish(room, winner)
                bang_engine.tournament_tick(self.bot)
        finished = bang_engine._tournament_get(tid)
        self.assertEqual(finished["status"], "finished")
        self.assertEqual(len(finished["data"]["rounds"]), 3)
        self.assertTrue(finished["data"]["champion"]["id"])

    def test_tournament_callback_is_scoped_to_its_group(self):
        bang_engine.create_tournament(self.bot, dict(self.msg, text="تورنمنت بنگ"))
        tournament = bang_engine._tournament_active(-123)
        callback = self.callback(f"bang:tourney:join:{tournament['tournament_id']}", 11)
        callback["message"]["chat"]["id"] = -999
        bang_engine.handle_callback(self.bot, callback)
        self.assertEqual(len(bang_engine._tournament_get(tournament["tournament_id"])["data"]["players"]), 1)

    def test_tournament_requires_four_players_and_has_capacity_limit(self):
        bang_engine.create_tournament(self.bot, dict(self.msg, text="تورنمنت بنگ"))
        tournament = bang_engine._tournament_active(-123)
        tid = tournament["tournament_id"]
        bang_engine.handle_callback(self.bot, self.callback(f"bang:tourney:start:{tid}", 10))
        self.assertEqual(bang_engine._tournament_get(tid)["status"], "registration")
        for uid in range(11, 27):
            bang_engine.handle_callback(self.bot, self.callback(f"bang:tourney:join:{tid}", uid))
        self.assertEqual(len(bang_engine._tournament_get(tid)["data"]["players"]), 16)

    def test_inter_clan_match_scores_weekly_monthly_leagues_and_xp(self):
        bang_engine._create_clan("10", "ستارگان")
        bang_engine._create_clan("11", "رقبا")
        bang_engine._join_clan("12", 1)
        bang_engine._join_clan("13", 2)
        for uid, name in (("10", "میزبان"), ("12", "هم‌تیمی"), ("11", "رقیب"), ("13", "هم‌تیمی رقیب")):
            bang_engine._profile(uid, name)
        room = {"room_id": "league-test", "chat_id": "-123", "host_id": "10",
                "state": "active", "created_at": 1,
                "data": {"players": [{"id": uid, "name": name} for uid, name in
                    (("10", "میزبان"), ("12", "هم‌تیمی"), ("11", "رقیب"), ("13", "هم‌تیمی رقیب"))]}}
        bang_engine._finish(room, "10")
        with bang_engine._db() as con:
            weekly = con.execute("SELECT points,wins,xp FROM mg_bang_clan_seasons WHERE clan_id=1 AND season_type='weekly'").fetchone()
            monthly = con.execute("SELECT points,wins FROM mg_bang_clan_seasons WHERE clan_id=1 AND season_type='monthly'").fetchone()
            rival = con.execute("SELECT points,wins FROM mg_bang_clan_seasons WHERE clan_id=2 AND season_type='monthly'").fetchone()
            xp = con.execute("SELECT xp FROM mg_bang_profiles WHERE user_id='10'").fetchone()["xp"]
        self.assertEqual((weekly["points"], weekly["wins"], weekly["xp"]), (4, 1, 100))
        self.assertEqual((monthly["points"], monthly["wins"]), (4, 1))
        self.assertEqual((rival["points"], rival["wins"]), (1, 0))
        self.assertEqual(xp, 200)

    def test_same_clan_match_does_not_score_team_league(self):
        bang_engine._create_clan("10", "هم‌تیمی‌ها")
        bang_engine._join_clan("11", 1)
        bang_engine._profile("10", "میزبان")
        bang_engine._profile("11", "بازیکن")
        room = {"room_id": "same-clan", "chat_id": "-123", "host_id": "10",
                "state": "active", "created_at": 1,
                "data": {"players": [{"id": "10", "name": "میزبان"}, {"id": "11", "name": "بازیکن"}]}}
        bang_engine._finish(room, "10")
        with bang_engine._db() as con:
            count = con.execute("SELECT COUNT(*) FROM mg_bang_clan_seasons").fetchone()[0]
        self.assertEqual(count, 0)

    def test_previous_season_champion_receives_permanent_badge(self):
        bang_engine._create_clan("10", "قهرمانان")
        with bang_engine._db() as con:
            con.execute("""INSERT INTO mg_bang_clan_seasons
                (clan_id,season_type,season_key,clan_name,played,wins,points,xp,updated_at)
                VALUES(1,'weekly','2000-W01','قهرمانان',4,3,13,300,1)""")
        bang_engine._finalize_clan_seasons()
        with bang_engine._db() as con:
            badge = con.execute("SELECT achievement_key FROM mg_bang_achievements WHERE user_id='10'").fetchone()
        self.assertEqual(badge["achievement_key"], "clan_champion_weekly_2000-W01")
        self.assertIn("قهرمان فصل هفتگی", bang_engine._achievement_text("10"))

    def test_tournament_history_command_shows_champion(self):
        bang_engine.create_tournament(self.bot, dict(self.msg, text="تورنمنت بنگ"))
        tournament = bang_engine._tournament_active(-123)
        tournament["status"] = "finished"
        tournament["data"]["champion"] = {"id": "10", "name": "قهرمان"}
        bang_engine._tournament_save(tournament)
        self.assertTrue(bang_engine.handle_message(self.bot, dict(self.msg, text="تاریخچه تورنمنت بنگ")))
        self.assertIn("قهرمان", self.bot.sent[-1][1])

    def test_owner_can_transfer_bang_xp_with_reason_and_audit(self):
        bang_engine._profile("21", "مبدا", xp=100)
        bang_engine._profile("22", "مقصد", xp=5)
        with patch.object(bang_engine, "OWNER_USERNAME", "masih_hack"):
            message = {"chat": {"id": -123, "type": "supergroup"},
                       "from": {"id": 999, "username": "masih_Hack"},
                       "text": "انتقال بنگ 21 22 30 دلیل اصلاح امتیاز مسابقه"}
            self.assertTrue(bang_engine.handle_message(self.bot, message))
        with bang_engine._db() as con:
            source = con.execute("SELECT xp FROM mg_bang_profiles WHERE user_id='21'").fetchone()["xp"]
            target = con.execute("SELECT xp FROM mg_bang_profiles WHERE user_id='22'").fetchone()["xp"]
            event = con.execute("SELECT event_type,payload_json FROM mg_bang_events").fetchone()
        self.assertEqual((source, target), (70, 35))
        self.assertEqual(event["event_type"], "xp_transfer")
        self.assertIn("اصلاح امتیاز مسابقه", event["payload_json"])

    def test_non_owner_cannot_transfer_bang_xp(self):
        bang_engine._profile("21", "مبدا", xp=100)
        bang_engine._profile("22", "مقصد", xp=5)
        with patch.object(bang_engine, "OWNER_USERNAME", "masih_hack"):
            message = {"chat": {"id": -123, "type": "supergroup"},
                       "from": {"id": 998, "username": "someone_else"},
                       "text": "انتقال بنگ 21 22 30 دلیل اصلاح امتیاز"}
            self.assertTrue(bang_engine.handle_message(self.bot, message))
        with bang_engine._db() as con:
            source = con.execute("SELECT xp FROM mg_bang_profiles WHERE user_id='21'").fetchone()["xp"]
            target = con.execute("SELECT xp FROM mg_bang_profiles WHERE user_id='22'").fetchone()["xp"]
        self.assertEqual((source, target), (100, 5))

    def test_reply_commands_show_the_replied_players_stats_and_achievements(self):
        for uid in (10, 11, 12, 13):
            bang_engine.observe_group_user({"chat": self.msg["chat"],
                "from": {"id": uid, "first_name": f"بازیکن{uid}"}})
        with patch.object(bang_engine.random, "sample",
                          return_value=[("10", "بازیکن10"), ("11", "بازیکن11"),
                                        ("12", "بازیکن12"), ("13", "بازیکن13")]):
            bang_engine.handle_message(self.bot, self.msg)
        stats_msg = dict(self.msg, text="آمار شلیک",
                         reply_to_message={"from": {"id": 10, "first_name": "بازیکن10"}})
        self.assertTrue(bang_engine.handle_message(self.bot, stats_msg))
        self.assertIn("بازیکن10", self.bot.sent[-1][1])
        badge_msg = dict(self.msg, text="افتخارات شلیک",
                         reply_to_message={"from": {"id": 10, "first_name": "بازیکن10"}})
        self.assertTrue(bang_engine.handle_message(self.bot, badge_msg))
        self.assertIn("افتخارات و رکوردهای BANG", self.bot.sent[-1][1])

    def test_reply_profile_commands_require_a_real_member_target(self):
        msg = dict(self.msg, text="آمار شلیک",
                   reply_to_message={"from": {"id": 0, "is_bot": True}})
        self.assertTrue(bang_engine.handle_message(self.bot, msg))
        self.assertIn("در پاسخ به پیام یک عضو", self.bot.sent[-1][1])

    def test_group_hall_of_fame_aggregates_real_quick_bang_records(self):
        for uid in (10, 11, 12, 13):
            bang_engine.observe_group_user({"chat": self.msg["chat"],
                "from": {"id": uid, "first_name": f"بازیکن{uid}"}})
        with patch.object(bang_engine.random, "sample",
                          return_value=[("10", "بازیکن10"), ("11", "بازیکن11"),
                                        ("12", "بازیکن12"), ("13", "بازیکن13")]):
            bang_engine.handle_message(self.bot, self.msg)
        self.assertTrue(bang_engine.handle_message(
            self.bot, dict(self.msg, text="تالار افتخارات بنگ")))
        report = self.bot.sent[-1][1]
        self.assertIn("تالار افتخارات BANG", report)
        self.assertIn("بازیکن10", report)
        self.assertIn("بهترین زنجیره", report)
        self.assertIn("\n", report)
        self.assertNotIn(r"\n", report)


    def test_persian_shot_words_trigger_group_scoring_and_include_the_sender(self):
        cases = [
            ("شلیک!", -123, 10, (10, 11, 12, 13)),
            ("پَخ", -456, 20, (20, 21, 22, 23)),
        ]
        samples = []
        for text, chat_id, shooter_id, ids in cases:
            chat = {"id": chat_id, "type": "supergroup"}
            for uid in ids:
                bang_engine.observe_group_user({
                    "chat": chat,
                    "from": {"id": uid, "first_name": f"بازیکن{uid}"},
                })
            samples.append([(str(uid), f"بازیکن{uid}") for uid in ids])
            message = {
                "chat": chat,
                "from": {"id": shooter_id, "first_name": f"بازیکن{shooter_id}"},
                "text": text,
                "message_id": abs(chat_id),
            }
            with patch.object(bang_engine.random, "sample", side_effect=samples[-1:]):
                self.assertTrue(bang_engine.handle_message(self.bot, message))
            with bang_engine._db() as con:
                event_count = con.execute(
                    "SELECT COUNT(*) FROM mg_bang_quick_events WHERE chat_id=?",
                    (str(chat_id),),
                ).fetchone()[0]
                shooter_score = con.execute(
                    "SELECT score FROM mg_bang_quick_scores WHERE chat_id=? AND user_id=?",
                    (str(chat_id), str(shooter_id)),
                ).fetchone()
            self.assertEqual(event_count, 1)
            self.assertIsNotNone(shooter_score)
            self.assertIn("MASIH BANG ARENA", self.bot.sent[-1][1])


    def test_free_shot_includes_sender_even_if_random_draw_misses_them(self):
        for uid in (10, 11, 12, 13, 14):
            bang_engine.observe_group_user({
                "chat": self.msg["chat"],
                "from": {"id": uid, "first_name": f"بازیکن{uid}"},
            })
        message = dict(self.msg, text="شلیک", message_id=24680)
        with patch.object(bang_engine.random, "sample", return_value=[
            ("11", "بازیکن11"), ("12", "بازیکن12"),
            ("13", "بازیکن13"), ("14", "بازیکن14"),
        ]):
            self.assertTrue(bang_engine.handle_message(self.bot, message))
        with bang_engine._db() as con:
            row = con.execute(
                "SELECT score FROM mg_bang_quick_scores WHERE chat_id='-123' AND user_id='10'"
            ).fetchone()
            event = con.execute(
                "SELECT details_json FROM mg_bang_quick_events WHERE chat_id='-123'"
            ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["score"], 2)
        participants = __import__("json").loads(event["details_json"])["participants"]
        self.assertIn("10", {str(player["user_id"]) for player in participants})


if __name__ == "__main__":
    unittest.main()
