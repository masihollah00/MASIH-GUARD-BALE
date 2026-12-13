import unittest
from unittest.mock import patch

import group_tools_service
from group_tools_service import handle_group_tools_message, handle_group_tools_callback


class FakeBot:
    def __init__(self):
        self.sent=[]
        self.answered=[]
        self.pinned=[]
    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id,text,kwargs))
        return {"message_id":123}
    def answer_callback(self, callback_id, text="", **kwargs):
        self.answered.append((callback_id,text,kwargs))
    def pin_chat_message(self, chat_id, message_id, **kwargs):
        self.pinned.append((chat_id,message_id,kwargs))
        return True


class GroupToolsAccessTests(unittest.TestCase):
    def setUp(self):
        self.bot=FakeBot()
        self.message={
            "chat":{"id":-100,"type":"supergroup"},
            "from":{"id":55,"first_name":"Admin"},
            "text":"پنل گروه",
        }

    def test_bare_panel_command_is_reserved_for_main_panel(self):
        message=dict(self.message)
        message["text"]="پنل"
        self.assertFalse(handle_group_tools_message(self.bot,message))
        self.assertEqual(self.bot.sent, [])

    @patch("group_tools_service.is_group_admin", return_value=True)
    def test_group_admin_can_open_panel(self, _admin):
        self.assertTrue(handle_group_tools_message(self.bot,self.message))
        self.assertIn("پنل مدیریت گروه",self.bot.sent[0][1])
        self.assertTrue(self.bot.sent[0][2]["reply_markup"]["inline_keyboard"])

    @patch("group_tools_service.is_group_admin", return_value=False)
    def test_regular_member_cannot_open_panel(self, _admin):
        self.assertTrue(handle_group_tools_message(self.bot,self.message))
        self.assertIn("فقط مدیران",self.bot.sent[0][1])
        self.assertNotIn("reply_markup",self.bot.sent[0][2])

    @patch("group_tools_service.is_group_admin", return_value=False)
    def test_regular_member_cannot_use_tag_callback(self, _admin):
        callback={
            "id":"cb1","data":"gt:tag:all",
            "from":{"id":55},
            "message":{"chat":{"id":-100,"type":"supergroup"},"message_id":10},
        }
        self.assertTrue(handle_group_tools_callback(self.bot,callback))
        self.assertTrue(self.bot.answered[0][2]["show_alert"])

    @patch("group_tools_service.is_group_admin", return_value=True)
    def test_admin_can_pin_replied_message(self, _admin):
        message=dict(self.message)
        message["text"]="پین"
        message["reply_to_message"]={"message_id":77}
        self.assertTrue(handle_group_tools_message(self.bot,message))
        self.assertEqual(self.bot.pinned[0][1],77)

    def test_non_group_callback_is_ignored(self):
        callback={"data":"mg:home","message":{"chat":{"id":1,"type":"private"}}}
        self.assertFalse(handle_group_tools_callback(self.bot,callback))

    @patch("group_tools_service._ensure")
    @patch("group_tools_service.record_message_event")
    @patch("group_tools_service.get_group_settings", return_value={"welcome_enabled": True})
    @patch("group_tools_service.connect")
    def test_welcome_mentions_member_by_clickable_id_and_full_name(self, _connect, _settings, _event, _ensure):
        from group_tools_service import record_group_activity
        member = {"id": 987, "first_name": "Ali", "last_name": "Test"}
        record_group_activity(self.bot, {"chat": {"id": -100, "type": "supergroup"}, "new_chat_members": [member]})
        sent = self.bot.sent[-1]
        self.assertIn('href="tg://user?id=987"', sent[1])
        self.assertIn("Ali Test", sent[1])
        self.assertEqual(sent[2]["parse_mode"], "HTML")

    @patch("group_tools_service._ensure")
    @patch("group_tools_service.record_message_event")
    @patch("group_tools_service.get_group_settings", return_value={"welcome_enabled": True})
    @patch("group_tools_service.connect")
    @patch("group_tools_service.log.exception")
    def test_welcome_send_failure_is_logged(self, log_error, _connect, _settings, _event, _ensure):
        from group_tools_service import record_group_activity
        def fail(*args, **kwargs):
            raise RuntimeError("send failed")
        self.bot.send_message = fail
        record_group_activity(self.bot, {"chat": {"id": -100, "type": "supergroup"}, "new_chat_members": [{"id": 987, "first_name": "Ali"}]})
        log_error.assert_called_once()


    @patch("group_tools_service.datetime")
    def test_welcome_template_renders_full_member_and_calendar_variables(self, mocked_datetime):
        from datetime import datetime, timezone
        from group_tools_service import _welcome_html
        fixed = datetime(2026, 12, 6, 12, 34, 56, tzinfo=timezone.utc)
        mocked_datetime.fromtimestamp.return_value = fixed.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Tehran"))
        mocked_datetime.now.return_value = fixed.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Tehran"))
        rendered = _welcome_html(
            {"id": -100, "title": "گروه تست"},
            {"id": 987, "first_name": "Ali", "last_name": "Test", "username": "ali_test"},
            {"welcome_text": "{name}|{group}|{time}|{date}|{weekday}|{week}|{username}|{id}|{group_id}"},
            {"date": int(fixed.timestamp())},
        )
        self.assertIn('href="tg://user?id=987">Ali Test</a>', rendered)
        self.assertIn("گروه تست", rendered)
        self.assertIn("ali_test", rendered)
        self.assertIn("987", rendered)
        self.assertIn("-100", rendered)
        self.assertNotIn("{weekday}", rendered)
        self.assertNotIn("{week}", rendered)

    def test_default_welcome_and_goodbye_templates_use_real_line_breaks(self):
        from group_tools_service import _welcome_html, _goodbye_html
        chat = {"id": -100, "title": "گروه آزمایشی"}
        member = {"id": 987, "first_name": "عضو"}
        welcome = _welcome_html(chat, member, {"mgx_onboarding_enabled": False}, {"date": 1796550000})
        goodbye = _goodbye_html(chat, member, {}, {"date": 1796550000})
        for rendered in (welcome, goodbye):
            self.assertIn("\n", rendered)
            self.assertNotIn(r"\n", rendered)

    @patch("group_tools_service._ensure")
    @patch("group_tools_service.record_message_event", return_value=True)
    @patch("group_tools_service.get_group_settings", return_value={"welcome_enabled": False})
    @patch("group_tools_service._record_daily_missions", return_value=(0, []))
    @patch("group_tools_service.connect")
    def test_level_up_notice_is_sent_only_on_each_30_message_milestone(
        self, connect_mock, _daily, _settings, _event, _ensure
    ):
        from group_tools_service import record_group_activity
        class Cursor:
            def __init__(self, count):
                self.count = count
            def fetchone(self):
                return {"message_count": self.count}
        class DB:
            def __init__(self, count):
                self.count = count
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def execute(self, *args):
                return Cursor(self.count)
        connect_mock.side_effect = [DB(29), DB(30), DB(31), DB(60)]
        message = {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 987, "first_name": "Ali", "last_name": "Test"},
            "text": "سلام",
        }
        for _ in range(4):
            record_group_activity(self.bot, message)
        notices = [item[1] for item in self.bot.sent if "ارتقای سطح فعالیت" in item[1]]
        self.assertEqual(len(notices), 2)
        self.assertIn("سطح <b>1</b>", notices[0])
        self.assertIn("سطح <b>2</b>", notices[1])
        self.assertIn("\n", notices[0])
        self.assertNotIn(r"\n", notices[0])
        self.assertIn('href="tg://user?id=987"', notices[0])

    @patch("group_tools_service._ensure")
    @patch("group_tools_service.record_message_event", return_value=False)
    @patch("group_tools_service.get_group_settings", return_value={"welcome_enabled": False})
    @patch("group_tools_service.connect")
    def test_duplicate_message_event_does_not_increment_level_or_notify(
        self, connect_mock, _settings, _event, _ensure
    ):
        from group_tools_service import record_group_activity
        record_group_activity(self.bot, {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 987, "first_name": "Ali"},
            "text": "duplicate",
        })
        connect_mock.assert_not_called()
        self.assertEqual(self.bot.sent, [])

    def test_goodbye_template_supports_name_group_time_and_weekday(self):
        from group_tools_service import _goodbye_html
        rendered = _goodbye_html(
            {"id": -100, "title": "گروه تست"},
            {"id": 987, "first_name": "Ali"},
            {"goodbye_text": "{name}|{group}|{time}|{date}|{weekday}|{week}|{id}"},
            {},
        )
        self.assertIn('href="tg://user?id=987">Ali</a>', rendered)
        self.assertIn("گروه تست", rendered)
        self.assertNotIn("{weekday}", rendered)
        self.assertNotIn("{week}", rendered)



    @patch("group_tools_service.send_group_stats_report")
    def test_bare_stats_command_sends_reference_dashboard_to_regular_members(self, send_report):
        message=dict(self.message)
        message["text"]="آمار"
        with patch("group_tools_service.is_group_admin", return_value=False):
            self.assertTrue(handle_group_tools_message(self.bot,message))
        send_report.assert_called_once_with(self.bot, self.message["chat"]["id"])
        self.assertEqual(self.bot.sent, [])

    @patch("group_tools_service._targets")
    @patch("group_tools_service.get_group_settings")
    @patch("group_tools_service.set_group_settings")
    @patch("group_tools_service.time.time", side_effect=[1000, 1061])
    def test_tag_pagination_covers_more_than_100_members_without_skips(
        self, _clock, save_settings, get_settings, targets
    ):
        from group_tools_service import _tag
        settings = {}
        get_settings.side_effect = lambda _chat_id: dict(settings)
        def save(_chat_id, value):
            settings.clear()
            settings.update(value)
        save_settings.side_effect = save
        targets.return_value = [(str(index), f"Member {index}") for index in range(135)]

        first = _tag(self.bot, -100, "all")
        first_message = self.bot.sent[-1][1]
        second = _tag(self.bot, -100, "all")
        second_message = self.bot.sent[-1][1]

        self.assertIn("به 30 نفر از 135", first)
        self.assertIn("برای ادامه تگ 105", first)
        self.assertIn("به 30 نفر از 135", second)
        self.assertIn("برای ادامه تگ 75", second)
        self.assertIn("user?id=0", first_message)
        self.assertIn("user?id=29", first_message)
        self.assertNotIn("user?id=30", first_message)
        self.assertIn("user?id=30", second_message)
        self.assertIn("user?id=59", second_message)
        self.assertIn("\n", first_message)
        self.assertNotIn(r"\n", first_message)
        self.assertEqual(settings["tag_offset_all"], 60)
        targets.assert_called_once_with(self.bot, -100, "all")

    @patch("group_tools_service._targets", return_value=[("7", "Member")])
    @patch("group_tools_service.get_group_settings", return_value={})
    @patch("group_tools_service.set_group_settings")
    def test_tag_delivery_failure_does_not_consume_page_or_cooldown(
        self, save_settings, _settings, _targets
    ):
        from group_tools_service import _tag
        def fail(*args, **kwargs):
            raise RuntimeError("simulated send failure")
        self.bot.send_message = fail
        result = _tag(self.bot, -100, "all")
        self.assertIn("نوبت ارسال حفظ شد", result)
        save_settings.assert_not_called()

    @patch("group_tools_service._tag", return_value="تگ انجام شد")
    @patch("group_tools_service.is_group_admin", return_value=True)
    def test_text_tag_active_command_is_admin_only_and_routed(self, _admin, tag):
        message=dict(self.message)
        message["text"]="تگ اعضای فعال"
        self.assertTrue(handle_group_tools_message(self.bot,message))
        tag.assert_called_once_with(self.bot,-100,"active")
        self.assertIn("تگ انجام شد",self.bot.sent[0][1])

    @patch("group_tools_service.is_group_admin", return_value=False)
    def test_regular_member_cannot_use_text_tag_command(self, _admin):
        message=dict(self.message)
        message["text"]="تگ همه اعضا"
        self.assertTrue(handle_group_tools_message(self.bot,message))
        self.assertIn("فقط برای مدیر",self.bot.sent[0][1])


    def test_daily_missions_cover_ten_increasing_message_milestones(self):
        from group_tools_service import DAILY_MISSIONS
        targets = [target for _key, target, _points, _title in DAILY_MISSIONS]
        self.assertEqual(len(DAILY_MISSIONS), 10)
        self.assertEqual(targets, sorted(set(targets)))
        self.assertEqual(targets[0], 100)
        self.assertEqual(targets[-1], 1000)
        self.assertTrue(all(target >= 100 for target in targets))
        self.assertTrue(all(points >= 10 for _key, _target, points, _title in DAILY_MISSIONS))

    @patch("group_tools_service._daily_mission_text", return_value="ماموریت آزمایشی")
    def test_daily_mission_commands_are_available_to_regular_members(self, mission_text):
        for command in ("ماموریت", "ماموریت روزانه", "جوایز من", "امتیاز من"):
            message = dict(self.message)
            message["text"] = command
            self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertEqual(mission_text.call_count, 4)
        self.assertIn("ماموریت آزمایشی", self.bot.sent[-1][1])

    @patch("group_tools_service._record_daily_missions", return_value=(15, [("عضو پرتلاش", 25)]))
    @patch("group_tools_service.record_message_event", return_value=True)
    @patch("group_tools_service.get_group_settings", return_value={"welcome_enabled": False})
    @patch("group_tools_service.connect")
    @patch("group_tools_service._ensure")
    def test_unique_group_message_grants_daily_mission_reward_notice(
        self, _ensure, _connect, _settings, _event, record_missions
    ):
        from group_tools_service import record_group_activity
        class Cursor:
            def fetchone(self):
                return {"message_count": 45}
        class DB:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def execute(self, *args): return Cursor()
        _connect.return_value = DB()
        record_group_activity(self.bot, {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 987, "first_name": "Ali"},
            "text": "سلام",
        })
        record_missions.assert_called_once_with(-100, 987)
        notices = [item[1] for item in self.bot.sent if "ماموریت روزانه تکمیل شد" in item[1]]
        self.assertEqual(len(notices), 1)
        self.assertIn("+25", notices[0])
        self.assertIn("\n", notices[0])
        self.assertNotIn(r"\n", notices[0])

    @patch("group_tools_service._level_leaderboard", return_value="جدول رتبه‌بندی آزمایشی")
    def test_activity_leaderboard_aliases_are_available_to_members(self, leaderboard):
        for command in ("رتبه‌بندی", "برترین اعضا", "جدول سطح"):
            message = dict(self.message)
            message["text"] = command
            self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertEqual(leaderboard.call_count, 3)
        self.assertIn("جدول رتبه‌بندی آزمایشی", self.bot.sent[-1][1])

    @patch("group_tools_service._level_text", return_value="پروفایل آزمایشی")
    def test_reply_profile_command_targets_replied_member(self, profile):
        message = dict(self.message)
        message["text"] = "پروفایل"
        message["reply_to_message"] = {"from": {"id": 777, "first_name": "Target"}}
        self.assertTrue(handle_group_tools_message(self.bot, message))
        profile.assert_called_once_with(-100, 777)
        self.assertIn("پروفایل آزمایشی", self.bot.sent[-1][1])

    @patch("group_tools_service._level_snapshot", return_value={
        "count": 44, "level": 1, "progress": 14, "rank": 2, "members": 9,
        "name": "<عضو>", "username": "member_test", "registered": True,
    })
    def test_member_profile_escapes_names_and_shows_progress_and_rank(self, _snapshot):
        from group_tools_service import _level_text
        rendered = _level_text(-100, 777)
        self.assertIn("&lt;عضو&gt;", rendered)
        self.assertIn("@member_test", rendered)
        self.assertIn("شناسه کاربری", rendered)
        self.assertIn("14/۳۰", rendered)
        self.assertIn("2 از 9", rendered)
        self.assertIn("\n", rendered)
        self.assertNotIn(r"\n", rendered)

    @patch("group_tools_service._redeem_mission_points")
    @patch("group_tools_service.is_group_admin", return_value=True)
    def test_admin_can_redeem_1000_mission_points_for_30_day_group_vip(self, _admin, redeem):
        from datetime import datetime, timezone
        redeem.return_value = (True, 75, datetime(2027, 1, 7, tzinfo=timezone.utc))
        message = dict(self.message)
        message["text"] = "خرید اشتراک با امتیاز"
        self.assertTrue(handle_group_tools_message(self.bot, message))
        redeem.assert_called_once_with(-100, 55)
        self.assertIn("۳۰ روز", self.bot.sent[-1][1])
        self.assertIn("۱۰۰۰ امتیاز", self.bot.sent[-1][1])
        self.assertIn("75", self.bot.sent[-1][1])

    @patch("group_tools_service._redeem_mission_points", return_value=(False, 999, None))
    @patch("group_tools_service.is_group_admin", return_value=True)
    def test_insufficient_mission_points_do_not_activate_vip(self, _admin, redeem):
        message = dict(self.message)
        message["text"] = "اشتراک رایگان"
        self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertIn("999", self.bot.sent[-1][1])
        self.assertIn("1,000", self.bot.sent[-1][1])

    @patch("group_tools_service._redeem_mission_points")
    @patch("group_tools_service.is_group_admin", return_value=False)
    def test_regular_member_cannot_spend_mission_points_for_group_vip(self, _admin, redeem):
        message = dict(self.message)
        message["text"] = "تمدید اشتراک با امتیاز"
        self.assertTrue(handle_group_tools_message(self.bot, message))
        redeem.assert_not_called()
        self.assertIn("فقط مدیر", self.bot.sent[-1][1])

    def test_mission_point_redemption_is_atomic_and_deducts_once(self):
        import sqlite3
        from group_tools_service import _redeem_mission_points
        from datetime import datetime, timezone
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            CREATE TABLE groups(
                chat_id TEXT PRIMARY KEY, access_until TEXT, trial_ends_at TEXT,
                vip_renewals INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE mg_daily_mission_rewards(
                chat_id TEXT, user_id TEXT, reward_points INTEGER
            );
            INSERT INTO groups(chat_id) VALUES('-100');
            INSERT INTO mg_daily_mission_rewards VALUES('-100','55',1200);
        """)
        with patch("group_tools_service.connect", return_value=connection):
            ok, remaining, until = _redeem_mission_points(-100, 55)
            self.assertTrue(ok)
            self.assertEqual(remaining, 200)
            self.assertIsNotNone(until)
            ok_again, remaining_again, _ = _redeem_mission_points(-100, 55)
            self.assertFalse(ok_again)
            self.assertEqual(remaining_again, 200)
        group = connection.execute("SELECT access_until,vip_renewals FROM groups WHERE chat_id='-100'").fetchone()
        self.assertEqual(group["vip_renewals"], 1)
        self.assertEqual(
            connection.execute("SELECT SUM(points) FROM mg_mission_point_spends").fetchone()[0],
            1000,
        )
        connection.close()


    @patch("group_tools_service._mission_leaderboard", return_value="جدول مأموریت آزمایشی")
    def test_mission_leaderboard_commands_are_available_to_members(self, leaderboard):
        for command in ("رتبه‌بندی مأموریت", "جدول امتیاز مأموریت", "برترین ماموریت‌ها"):
            message = dict(self.message)
            message["text"] = command
            self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertEqual(leaderboard.call_count, 3)
        self.assertIn("جدول مأموریت آزمایشی", self.bot.sent[-1][1])

    def test_mission_leaderboard_calculates_available_points_and_escapes_names(self):
        import sqlite3
        from group_tools_service import _mission_leaderboard
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.executescript("""
            CREATE TABLE mg_group_members(
                chat_id TEXT,user_id TEXT,first_name TEXT,username TEXT
            );
            CREATE TABLE mg_daily_mission_rewards(
                chat_id TEXT,user_id TEXT,reward_points INTEGER
            );
            CREATE TABLE mg_mission_point_spends(
                chat_id TEXT,user_id TEXT,points INTEGER
            );
            INSERT INTO mg_group_members VALUES('-100','55','<Ali>','ali');
            INSERT INTO mg_group_members VALUES('-100','56','Sara','sara');
            INSERT INTO mg_daily_mission_rewards VALUES('-100','55',1500);
            INSERT INTO mg_daily_mission_rewards VALUES('-100','56',1000);
            INSERT INTO mg_mission_point_spends VALUES('-100','55',1000);
        """)
        with patch("group_tools_service._ensure"), patch("group_tools_service.connect", return_value=connection):
            rendered = _mission_leaderboard(-100)
        self.assertIn("&lt;Ali&gt;", rendered)
        self.assertIn("500", rendered)
        self.assertIn("1,000", rendered)
        self.assertLess(rendered.index("Sara"), rendered.index("&lt;Ali&gt;"))
        self.assertIn("\n", rendered)
        self.assertNotIn(r"\n", rendered)
        connection.close()


    @patch("group_tools_service._top_chatters")
    @patch("group_tools_service._report_metrics", return_value=(245, 12, {}))
    def test_activity_leaderboards_use_real_period_metrics_and_escape_names(self, metrics, top):
        from group_tools_service import _activity_leaderboard
        top.return_value = [{"name": "<Ali>", "messages": 80}, {"name": "Sara", "messages": 55}]
        for days, label in ((1, "روزانه"), (7, "هفتگی"), (30, "ماهانه")):
            rendered = _activity_leaderboard(-100, days)
            self.assertIn(label, rendered)
            self.assertIn("245", rendered)
            self.assertIn("12", rendered)
            self.assertIn("&lt;Ali&gt;", rendered)
            self.assertIn("80", rendered)
        self.assertEqual(metrics.call_count, 3)
        self.assertEqual(top.call_count, 3)
        self.assertTrue(all(call.kwargs["limit"] == 10 for call in top.call_args_list))

    @patch("group_tools_service._activity_leaderboard", return_value="رتبه‌بندی بازه‌ای")
    def test_daily_weekly_monthly_activity_rank_commands(self, leaderboard):
        for command in ("رتبه روزانه فعالیت", "رتبه هفتگی فعالیت", "رتبه ماهانه فعالیت"):
            message = dict(self.message)
            message["text"] = command
            self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertEqual([call.args[1] for call in leaderboard.call_args_list], [1, 7, 30])
        self.assertIn("رتبه‌بندی بازه‌ای", self.bot.sent[-1][1])

    @patch("group_tools_service._report_metrics", side_effect=RuntimeError("db unavailable"))
    def test_activity_leaderboard_returns_safe_error_when_metrics_fail(self, _metrics):
        from group_tools_service import _activity_leaderboard
        rendered = _activity_leaderboard(-100, 7)
        self.assertIn("در دسترس نیست", rendered)
        self.assertNotIn("db unavailable", rendered)



    @patch("group_tools_service._ensure")
    @patch("group_tools_service.connect")
    def test_inactivity_report_uses_observed_last_seen_and_escapes_names(self, connect_mock, _ensure):
        import sqlite3
        from datetime import datetime, timezone, timedelta
        from group_tools_service import _inactivity_report
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE mg_group_members(chat_id TEXT,user_id TEXT,first_name TEXT,username TEXT,last_seen TEXT)")
        old = (datetime.now(timezone.utc) - timedelta(days=12)).isoformat()
        recent = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        connection.execute("INSERT INTO mg_group_members VALUES(?,?,?,?,?)", ("-100","55","<Ali>","ali",old))
        connection.execute("INSERT INTO mg_group_members VALUES(?,?,?,?,?)", ("-100","56","Sara","sara",recent))
        connect_mock.return_value = connection
        rendered = _inactivity_report(-100, 7)
        self.assertIn("&lt;Ali&gt;", rendered)
        self.assertIn("tg://user?id=55", rendered)
        self.assertNotIn("Sara", rendered)
        self.assertIn("فقط بر اساس پیام", rendered)
        connection.close()

    @patch("group_tools_service._inactivity_report", return_value="گزارش کم‌فعال‌ها")
    @patch("group_tools_service.is_group_admin", return_value=True)
    @patch("group_tools_service.get_group_settings", return_value={"mg_inactivity_alert_enabled": True, "mg_inactivity_days": 14})
    def test_admin_can_request_enabled_inactivity_report(self, _settings, _admin, report):
        message = dict(self.message)
        message["text"] = "گزارش کم‌فعال‌ها"
        self.assertTrue(handle_group_tools_message(self.bot, message))
        report.assert_called_once_with(-100, 14)
        self.assertIn("گزارش کم‌فعال‌ها", self.bot.sent[-1][1])

    @patch("group_tools_service.is_group_admin", return_value=True)
    @patch("group_tools_service.get_group_settings", return_value={"mg_inactivity_alert_enabled": False})
    def test_inactivity_report_is_disabled_by_default(self, _settings, _admin):
        message = dict(self.message)
        message["text"] = "گزارش کم‌فعال‌ها"
        self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertIn("خاموش است", self.bot.sent[-1][1])

    @patch("group_tools_service.is_group_admin", return_value=False)
    def test_non_admin_cannot_request_inactivity_report(self, _admin):
        message = dict(self.message)
        message["text"] = "گزارش کم‌فعال‌ها"
        self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertIn("فقط برای مدیران", self.bot.sent[-1][1])

    @patch("group_tools_service.is_group_admin", return_value=True)
    @patch("group_tools_service.get_group_settings", return_value={})
    @patch("group_tools_service.set_group_settings")
    def test_admin_can_enable_inactivity_alert(self, save, settings, _admin):
        message = dict(self.message)
        message["text"] = "تنظیم هشدار فعالیت"
        self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertTrue(settings.return_value["mg_inactivity_alert_enabled"])
        save.assert_called_once()
        self.assertIn("روشن شد", self.bot.sent[-1][1])

    @patch("group_tools_service.is_group_admin", return_value=True)
    @patch("group_tools_service.get_group_settings", return_value={})
    @patch("group_tools_service.set_group_settings")
    def test_admin_can_set_supported_inactivity_window(self, save, settings, _admin):
        message = dict(self.message)
        message["text"] = "تنظیم هشدار فعالیت ۱۴"
        self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertEqual(settings.return_value["mg_inactivity_days"], 14)
        save.assert_called_once()
        self.assertIn("<b>۱۴</b> روز", self.bot.sent[-1][1])

    @patch("group_tools_service.is_group_admin", return_value=True)
    @patch("group_tools_service.get_group_settings", return_value={"mg_inactivity_alert_enabled": True})
    @patch("group_tools_service.set_group_settings")
    def test_admin_can_disable_inactivity_alert(self, save, settings, _admin):
        message = dict(self.message)
        message["text"] = "خاموشی هشدار فعالیت"
        self.assertTrue(handle_group_tools_message(self.bot, message))
        self.assertFalse(settings.return_value["mg_inactivity_alert_enabled"])
        save.assert_called_once()
        self.assertIn("خاموش شد", self.bot.sent[-1][1])



    def test_detailed_stats_dashboard_has_long_sections_and_accurate_trend(self):
        class Cursor:
            def fetchone(self):
                return {"n": 12, "total": 900, "active7": 8, "active30": 10, "new7": 2}
        class DB:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def execute(self, *args): return Cursor()
        with patch.object(group_tools_service, "_ensure"), patch.object(group_tools_service, "connect", return_value=DB()), patch.object(group_tools_service, "_report_metrics", side_effect=[(20, 4, [0]*24), (140, 8, [0]*23+[12]), (400, 10, [0]*24), (100, 6, [0]*24)]), patch.object(group_tools_service, "_top_chatters", return_value=[{"name":"Member","messages":50}]):
            body = group_tools_service._stats(-100)
        self.assertIn("مرکز تحلیل گروه", body)
        self.assertIn("نمای کلی اعضا", body)
        self.assertIn("عملکرد پیام‌ها", body)
        self.assertIn("پنج عضو برتر", body)
        self.assertIn("ساعت پرترافیک گروه", body)
        self.assertIn("+40.0٪", body)
        self.assertIn("قطعی ربات", body)


if __name__=="__main__":
    unittest.main()
