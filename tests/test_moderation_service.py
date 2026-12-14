import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import moderation_service
import database
from font_service import font_variants


class FakeBot:
    def __init__(self):
        self.deleted=[];self.sent=[];self.answers=[];self.edits=[]
        self.members={};self.restrictions=[]
    def delete_message(self,chat_id,message_id):self.deleted.append((chat_id,message_id));return True
    def send_message(self,chat_id,text,**kwargs):self.sent.append((chat_id,text,kwargs));return True
    def answer_callback(self,callback_id,text='',**kwargs):self.answers.append((callback_id,text,kwargs));return True
    def edit_message_text(self,chat_id,message_id,text,**kwargs):self.edits.append((chat_id,message_id,text,kwargs));return True
    def get_chat_member(self,chat_id,user_id):return self.members.get(str(user_id), {})
    def get_chat(self,chat_id):return {'permissions':{'can_send_messages':True,'can_send_media_messages':True}}
    def restrict_chat_member(self,chat_id,user_id,permissions,**kwargs):self.restrictions.append((chat_id,user_id,permissions,kwargs));return True


class ModerationTests(unittest.TestCase):
    def setUp(self):
        moderation_service._DUPLICATES.clear()
        moderation_service._FLOOD.clear()
        moderation_service._MOD_NOTICE.clear()
        self.bot=FakeBot()

    def msg(self,uid,mid,text):
        return {"chat":{"id":-800,"type":"supergroup"},
                "from":{"id":uid,"first_name":"Member"},
                "message_id":mid,"text":text}

    def test_moderation_event_stores_metadata_without_message_content(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch('database.DB_PATH', Path(folder) / 'moderation.sqlite3'):
                moderation_service._record_moderation_event(-800, 42, 'phishing', True)
                with database.connect() as db:
                    row = db.execute('SELECT chat_id,user_id,rule,removed FROM mg_moderation_events').fetchone()
                self.assertEqual(tuple(row), ('-800', '42', 'phishing', 1))
    def test_moderation_events_older_than_30_days_are_pruned(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch('database.DB_PATH', Path(folder) / 'moderation.sqlite3'):
                with database.connect() as db:
                    db.execute('''CREATE TABLE mg_moderation_events(
                        id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
                        user_id TEXT NOT NULL, rule TEXT NOT NULL,
                        removed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)''')
                    db.execute("INSERT INTO mg_moderation_events(chat_id,user_id,rule,removed,created_at) VALUES('g','u','link',1,'2020-01-01T00:00:00+00:00')")
                moderation_service._record_moderation_event('g', 'u2', 'phishing', False)
                with database.connect() as db:
                    rows = db.execute('SELECT user_id FROM mg_moderation_events ORDER BY id').fetchall()
                self.assertEqual([row['user_id'] for row in rows], ['u2'])
    def test_same_message_from_different_users_is_not_duplicate(self):
        first=self.msg(1,1,"سلام به همه")
        second=self.msg(2,2,"سلام به همه")
        self.assertFalse(moderation_service.moderate_group_content(self.bot,first))
        self.assertFalse(moderation_service.moderate_group_content(self.bot,second))

    def test_repeated_same_user_message_is_removed(self):
        first=self.msg(1,1,"این یک پیام تکراری است")
        second=self.msg(1,2,"این یک پیام تکراری است")
        self.assertFalse(moderation_service.moderate_group_content(self.bot,first))
        self.assertTrue(moderation_service.moderate_group_content(self.bot,second))
        self.assertIn((-800,2),self.bot.deleted)
        notice = self.bot.sent[-1][1]
        self.assertIn("『 <b>MASIH GUARD</b> 』", notice)
        self.assertIn("مرکز هوشمند امنیت گروه", notice)
        self.assertIn("پیام تکراری", notice)
        self.assertIn("پیام متخلف با موفقیت حذف شد", notice)
        self.assertIn("<code>1</code>", notice)

    def test_ordinary_buy_sell_discussion_is_not_auto_ad(self):
        message=self.msg(3,3,"در مورد خرید و فروش کتاب صحبت کنیم")
        self.assertFalse(moderation_service.moderate_group_content(self.bot,message))

    def test_vip_custom_blocklist_is_connected_to_live_moderation(self):
        message = self.msg(31, 301, "عبارت اختصاصی ممنوع")
        with patch.object(moderation_service, "_admin", return_value=False), \
             patch("database.get_group_settings", return_value={}), \
             patch("vip_security_service.custom_violation", return_value="عبارت اختصاصی"), \
             patch.object(moderation_service, "_remove_message", return_value=True):
            self.assertTrue(moderation_service.moderate_group_content(self.bot, message))
        self.assertIn("واژه ممنوع سفارشی", self.bot.sent[-1][1])

    def test_vip_emergency_mode_uses_stricter_flood_threshold(self):
        moderation_service._FLOOD.clear()
        with patch.object(moderation_service, "_admin", return_value=False), \
             patch("database.get_group_settings", return_value={"vip_emergency_mode": True}), \
             patch("vip_security_service.group_vip_active", return_value=True), \
             patch("vip_security_service.custom_violation", return_value=None), \
             patch("moderation_rules.detect_violation", return_value=None), \
             patch.object(moderation_service, "_remove_message", return_value=True):
            outcomes = [
                moderation_service.moderate_group_content(self.bot, self.msg(32, 400 + index, f"پیام عادی {index}"))
                for index in range(6)
            ]
        self.assertEqual(outcomes[:5], [False] * 5)
        self.assertTrue(outcomes[5])

    def test_slash_command_bursts_are_rate_limited(self):
        for index in range(8):
            message=self.msg(9,index+1,f"/fake{index}")
            self.assertFalse(moderation_service.moderate_group_content(self.bot,message))
        ninth=self.msg(9,9,"/fake9")
        self.assertTrue(moderation_service.moderate_group_content(self.bot,ninth))
        self.assertIn((-800,9),self.bot.deleted)


    def test_unmute_callback_requires_requesting_admin(self):
        callback={'id':'cb1','data':'mgunmute:confirm:42:7','from':{'id':8},
                  'message':{'message_id':50,'chat':{'id':-800,'type':'supergroup'}}}
        with patch.object(moderation_service,'_admin',return_value=True):
            self.assertTrue(moderation_service.handle_unmute_callback(self.bot,callback))
        self.assertEqual(self.bot.restrictions,[])
        self.assertTrue(self.bot.answers[-1][2].get('show_alert'))

    def test_unmute_callback_restores_group_default_permissions(self):
        callback={'id':'cb2','data':'mgunmute:confirm:42:7','from':{'id':7},
                  'message':{'message_id':50,'chat':{'id':-800,'type':'supergroup'}}}
        self.bot.members['42']={'status':'restricted'}
        with patch.object(moderation_service,'_admin',return_value=True):
            self.assertTrue(moderation_service.handle_unmute_callback(self.bot,callback))
        self.assertEqual(len(self.bot.restrictions),1)
        self.assertTrue(self.bot.restrictions[0][2]['can_send_messages'])
        self.assertEqual(self.bot.edits[-1][1],50)

    def test_unmute_cancel_does_not_change_permissions(self):
        callback={'id':'cb3','data':'mgunmute:cancel:42:7','from':{'id':7},
                  'message':{'message_id':51,'chat':{'id':-800,'type':'supergroup'}}}
        with patch.object(moderation_service,'_admin',return_value=True):
            self.assertTrue(moderation_service.handle_unmute_callback(self.bot,callback))
        self.assertEqual(self.bot.restrictions,[])

    def test_muted_member_attempt_deletes_message_and_notifies(self):
        self.bot.members['42']={'status':'restricted','can_send_messages':False}
        message={'chat':{'id':-800,'type':'supergroup'},'from':{'id':42,'first_name':'Member'},
                 'message_id':88,'text':'سلام'}
        self.assertTrue(moderation_service.handle_muted_member_attempt(self.bot,message))
        self.assertIn((-800,88),self.bot.deleted)
        self.assertIn('محدودیت ارسال پیام فعال است',self.bot.sent[-1][1])

    def _warning_message(self, text):
        message = self.msg(7, 700, text)
        message["reply_to_message"] = {"from": {"id": 42, "first_name": "Target"}}
        return message

    def test_warning_records_are_persistent_and_visible(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch("database.DB_PATH", Path(folder) / "warnings.sqlite3"):
                with patch.object(moderation_service, "resolve_custom_alias", return_value=None):
                    with patch.object(moderation_service, "_group_trial", return_value=True):
                        with patch.object(moderation_service, "_admin", side_effect=[True, False, True, False]):
                            self.assertTrue(moderation_service.handle_group_message(self.bot, self._warning_message("اخطار رعایت قوانین")))
                            self.assertIn("تعداد اخطارها: <b>1</b>", self.bot.sent[-1][1])
                            self.assertTrue(moderation_service.handle_group_message(self.bot, self._warning_message("اخطارها")))
                            self.assertIn("مجموع اخطارهای ثبت‌شده: <b>1</b>", self.bot.sent[-1][1])

    def test_third_warning_attempts_ten_minute_mute(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch("database.DB_PATH", Path(folder) / "warnings.sqlite3"):
                with patch.object(moderation_service, "resolve_custom_alias", return_value=None):
                    with patch.object(moderation_service, "_group_trial", return_value=True):
                        with patch.object(moderation_service, "_admin", side_effect=[True, False, True, False, True, False]):
                            for _ in range(3):
                                self.assertTrue(moderation_service.handle_group_message(
                                    self.bot, self._warning_message("اخطار مورد آزمایش")
                                ))
                            self.assertEqual(len(self.bot.restrictions), 1)
                            self.assertIn("محدودیت سکوت ۱۰ دقیقه‌ای اعمال شد", self.bot.sent[-1][1])

    def test_clear_warning_command_resets_member_case(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch("database.DB_PATH", Path(folder) / "warnings.sqlite3"):
                with patch.object(moderation_service, "resolve_custom_alias", return_value=None):
                    with patch.object(moderation_service, "_group_trial", return_value=True):
                        with patch.object(moderation_service, "_admin", side_effect=[True, False, True, False, True, False]):
                            moderation_service.handle_group_message(self.bot, self._warning_message("اخطار آزمایشی"))
                            moderation_service.handle_group_message(self.bot, self._warning_message("پاک کردن اخطار"))
                            moderation_service.handle_group_message(self.bot, self._warning_message("اخطارها"))
                            self.assertIn("مجموع اخطارهای ثبت‌شده: <b>0</b>", self.bot.sent[-1][1])

    def test_security_report_summarizes_group_events_without_exposing_member_ids(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch("database.DB_PATH", Path(folder) / "security.sqlite3"):
                moderation_service._record_moderation_event(-800, 41, "link", True)
                moderation_service._record_moderation_event(-800, 42, "phishing", False)
                moderation_service._record_moderation_event(-801, 99, "adult", True)
                with patch.object(moderation_service, "resolve_custom_alias", return_value=None), \
                     patch.object(moderation_service, "_group_trial", return_value=True), \
                     patch.object(moderation_service, "_admin", return_value=True):
                    message = self.msg(7, 701, "گزارش امنیتی گروه")
                    self.assertTrue(moderation_service.handle_group_message(self.bot, message))
                report = self.bot.sent[-1][1]
                self.assertIn("گزارش امنیتی گروه", report)
                self.assertIn("رویدادهای شناسایی‌شده: <b>2</b>", report)
                self.assertIn("حذف موفق پیام‌ها: <b>1</b>", report)
                self.assertIn("لینک", report)
                self.assertIn("فیشینگ و سرقت حساب", report)
                self.assertNotIn("41", report)
                self.assertNotIn("42", report)
                self.assertIn("\n", report)
                self.assertNotIn(r"\n", report)

    def test_security_report_empty_period_is_safe_and_persian(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch("database.DB_PATH", Path(folder) / "empty-security.sqlite3"):
                report = moderation_service._security_report_text(-800)
        self.assertIn("گزارش امنیتی گروه", report)
        self.assertIn("در هفت روز اخیر تخلف ثبت‌شده‌ای وجود ندارد", report)
        self.assertIn("متن پیام‌ها و شناسه اعضا", report)
        self.assertIn("\n", report)
        self.assertNotIn(r"\n", report)

    def test_security_report_is_restricted_to_confirmed_group_admins(self):
        with patch.object(moderation_service, "resolve_custom_alias", return_value=None), \
             patch.object(moderation_service, "_group_trial", return_value=True), \
             patch.object(moderation_service, "_admin", return_value=False):
            self.assertTrue(moderation_service.handle_group_message(
                self.bot, self.msg(7, 702, "گزارش امنیتی")
            ))
        self.assertIn("فقط برای مدیران تأییدشده", self.bot.sent[-1][1])


    def test_auto_strike_commands_show_enable_and_disable_group_setting(self):
        settings_state = {}
        with patch("database.get_group_settings", side_effect=lambda chat_id: dict(settings_state)), \
             patch("database.set_group_settings", side_effect=lambda chat_id, value: settings_state.update(value)), \
             patch.object(moderation_service, "resolve_custom_alias", return_value=None), \
             patch.object(moderation_service, "_group_trial", return_value=True), \
             patch.object(moderation_service, "_admin", return_value=True):
            status = self.msg(7, 710, "وضعیت اخطار خودکار")
            self.assertTrue(moderation_service.handle_group_message(self.bot, status))
            self.assertIn("وضعیت: <b>خاموش</b>", self.bot.sent[-1][1])

            enable = self.msg(7, 711, "اخطار خودکار روشن")
            self.assertTrue(moderation_service.handle_group_message(self.bot, enable))
            self.assertIn("وضعیت: <b>روشن</b>", self.bot.sent[-1][1])
            self.assertTrue(settings_state["mg_auto_moderation_strikes"])

            disable = self.msg(7, 712, "اخطار خودکار خاموش")
            self.assertTrue(moderation_service.handle_group_message(self.bot, disable))
            self.assertIn("وضعیت: <b>خاموش</b>", self.bot.sent[-1][1])
            self.assertFalse(settings_state["mg_auto_moderation_strikes"])

    def test_auto_strike_commands_are_admin_only(self):
        with patch.object(moderation_service, "resolve_custom_alias", return_value=None), \
             patch.object(moderation_service, "_group_trial", return_value=True), \
             patch.object(moderation_service, "_admin", return_value=False):
            self.assertTrue(moderation_service.handle_group_message(
                self.bot, self.msg(8, 713, "اخطار خودکار روشن")
            ))
        self.assertIn("فقط برای مدیران تأییدشده", self.bot.sent[-1][1])

    def test_configured_flood_threshold_is_applied(self):
        settings = {"moderation_flood_limit": 3, "moderation_flood_window_seconds": 10}
        with patch("database.get_group_settings", return_value=settings), \
             patch("moderation_service._admin", return_value=False), \
             patch("moderation_service.time.monotonic", return_value=100), \
             patch("moderation_service._record_moderation_event"), \
             patch("moderation_service._security_notice"):
            self.assertFalse(moderation_service.moderate_group_content(self.bot, self.msg(90, 900, "پیام اول")))
            self.assertFalse(moderation_service.moderate_group_content(self.bot, self.msg(90, 901, "پیام دوم")))
            self.assertFalse(moderation_service.moderate_group_content(self.bot, self.msg(90, 902, "پیام سوم")))
            self.assertTrue(moderation_service.moderate_group_content(self.bot, self.msg(90, 903, "پیام چهارم")))
        self.assertIn((-800, 903), self.bot.deleted)

    def test_auto_strikes_count_unique_messages_in_24_hours(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch("database.DB_PATH", Path(folder) / "auto-strikes.sqlite3"):
                self.assertEqual(moderation_service._record_auto_violation(-800, 42, 100, "link"), 1)
                self.assertEqual(moderation_service._record_auto_violation(-800, 42, 100, "link"), 1)
                self.assertEqual(moderation_service._record_auto_violation(-800, 42, 101, "flood"), 2)
                self.assertEqual(moderation_service._record_auto_violation(-800, 42, 102, "duplicate"), 3)
                self.assertEqual(moderation_service._record_auto_violation(-800, 43, 103, "link"), 1)

    def test_auto_strike_restriction_is_off_by_default(self):
        message = self.msg(52, 520, "bad message")
        with patch("database.get_group_settings", return_value={}), \
             patch("moderation_service._admin", return_value=False), \
             patch("moderation_service._remove_message", return_value=True), \
             patch("moderation_service._record_moderation_event"), \
             patch("moderation_rules.detect_violation", return_value="link"), \
             patch("moderation_service._record_auto_violation") as strikes:
            self.assertTrue(moderation_service.moderate_group_content(self.bot, message))
        strikes.assert_not_called()
        self.assertEqual(self.bot.restrictions, [])

    def test_auto_strike_restriction_triggers_at_third_unique_violation(self):
        message = self.msg(53, 530, "bad message")
        with patch("database.get_group_settings", return_value={"mg_auto_moderation_strikes": True}), \
             patch("moderation_service._admin", return_value=False), \
             patch("moderation_service._remove_message", return_value=True), \
             patch("moderation_service._record_moderation_event"), \
             patch("moderation_rules.detect_violation", return_value="link"), \
             patch("moderation_service._record_auto_violation", return_value=3) as strikes:
            self.assertTrue(moderation_service.moderate_group_content(self.bot, message))
        strikes.assert_called_once_with(-800, "53", 530, "link")
        self.assertEqual(len(self.bot.restrictions), 1)
        self.assertIn("تخلف شماره 3", self.bot.sent[-1][1])
        self.assertIn("محدودیت سکوت ۱۰ دقیقه‌ای نیز اعمال شد", self.bot.sent[-1][1])

    def test_200_font_outputs_are_unique(self):
        variants=font_variants("Masih Hackring")
        self.assertEqual(len(variants),200)
        self.assertEqual(len({value for _,value in variants}),200)


    def test_duplicate_fingerprint_ignores_spacing_punctuation_and_arabic_variants(self):
        first = moderation_service._duplicate_fingerprint("سلام،   دنیا!")
        second = moderation_service._duplicate_fingerprint("سَلام دنیا")
        third = moderation_service._duplicate_fingerprint("سلام\u200cدنیا")
        self.assertEqual(first, second)
        self.assertEqual(first, third)


    def test_forwarded_location_and_contact_locks_remove_messages(self):
        cases = [
            ({"forward_from": {"id": 99}}, "forward"),
            ({"location": {"latitude": 50.0, "longitude": 8.0}}, "location"),
            ({"contact": {"phone_number": "000", "first_name": "Test"}}, "contact"),
        ]
        for index, (extra, key) in enumerate(cases, 1):
            message = self.msg(55, 550 + index, "محتوا")
            message.update(extra)
            settings = {"moderation_media_locks": {key: True}}
            with patch.object(moderation_service, "_admin", return_value=False), patch("database.get_group_settings", return_value=settings), patch("vip_security_service.custom_violation", return_value=None), patch.object(moderation_service, "_remove_message", return_value=True), patch.object(moderation_service, "_record_moderation_event"), patch.object(moderation_service, "_security_notice"):
                self.assertTrue(moderation_service.moderate_group_content(self.bot, message))


    def test_content_locks_apply_to_admin_exemptions_and_mixed_forwarded_media(self):
        message = self.msg(55, 559, "متن")
        message["photo"] = [{"file_id": "photo"}]
        message["forward_origin"] = {"type": "user", "sender_user": {"id": 99}}
        settings = {"moderation_media_locks": {"forward": True}}
        with patch.object(moderation_service, "_admin", return_value=False), patch("database.get_group_settings", return_value=settings), patch("vip_security_service.custom_violation", return_value=None), patch.object(moderation_service, "_remove_message", return_value=True), patch.object(moderation_service, "_record_moderation_event"), patch.object(moderation_service, "_security_notice"):
            self.assertTrue(moderation_service.moderate_group_content(self.bot, message))
        with patch.object(moderation_service, "_admin", return_value=True), patch("database.get_group_settings", return_value=settings), patch("vip_security_service.custom_violation", return_value=None):
            self.assertFalse(moderation_service.moderate_group_content(self.bot, message))


if __name__=="__main__":
    unittest.main()
    def test_advertising_report_counts_only_ads_for_requested_group(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch("database.DB_PATH", Path(folder) / "ads.sqlite3"):
                moderation_service._record_moderation_event(-800, 41, "ads", True)
                moderation_service._record_moderation_event(-800, 42, "link", True)
                moderation_service._record_moderation_event(-801, 99, "ads", True)
                report = moderation_service._advertising_report_text(-800)
        self.assertIn("گزارش هوشمند تبلیغات", report)
        self.assertIn("۰۱", report)
        self.assertNotIn("41", report)
        self.assertNotIn("42", report)


    def test_advertising_exempt_user_skips_only_ad_filter(self):
        message = self.msg(88, 881, "فروش ویژه، همین حالا بخر")
        with patch.object(moderation_service, "_admin", return_value=False), patch("database.get_group_settings", return_value={"moderation_ad_exempt_users": ["88"]}), patch("vip_security_service.custom_violation", return_value=None):
            self.assertFalse(moderation_service.moderate_group_content(self.bot, message))
        message["text"] = "https://evil.example"
        with patch.object(moderation_service, "_admin", return_value=False), patch("database.get_group_settings", return_value={"moderation_ad_exempt_users": ["88"]}), patch("vip_security_service.custom_violation", return_value=None), patch.object(moderation_service, "_remove_message", return_value=True):
            self.assertTrue(moderation_service.moderate_group_content(self.bot, message))


    def test_slowmode_blocks_early_messages_and_exempts_admins(self):
        moderation_service._SLOWMODE.clear()
        settings = {"moderation_slowmode_seconds": 10}
        with patch.object(moderation_service, "_admin", return_value=False), patch("database.get_group_settings", return_value=settings), patch("vip_security_service.custom_violation", return_value=None), patch.object(moderation_service, "_remove_message", return_value=True), patch.object(moderation_service.time, "monotonic", side_effect=[100.0, 104.0, 104.0]), patch.object(moderation_service, "_record_moderation_event"), patch.object(moderation_service, "_security_notice"):
            self.assertFalse(moderation_service.moderate_group_content(self.bot, self.msg(42, 1, "پیام اول")))
            self.assertTrue(moderation_service.moderate_group_content(self.bot, self.msg(42, 2, "پیام دوم")))
        self.assertTrue(moderation_service._SLOWMODE["-800:42"] == 100.0)
        moderation_service._SLOWMODE.clear()
        with patch.object(moderation_service, "_admin", return_value=True), patch("database.get_group_settings", return_value=settings), patch("vip_security_service.custom_violation", return_value=None):
            self.assertFalse(moderation_service.moderate_group_content(self.bot, self.msg(42, 3, "پیام مدیر")))


    def test_media_lock_removes_locked_photo_for_non_admin(self):
        message = self.msg(55, 550, "عکس")
        message["photo"] = [{"file_id": "photo"}]
        with patch.object(moderation_service, "_admin", return_value=False), patch("database.get_group_settings", return_value={"moderation_media_locks": {"photo": True}}), patch("vip_security_service.custom_violation", return_value=None), patch.object(moderation_service, "_remove_message", return_value=True), patch.object(moderation_service, "_record_moderation_event"), patch.object(moderation_service, "_security_notice"):
            self.assertTrue(moderation_service.moderate_group_content(self.bot, message))

    def test_trusted_member_bypasses_rate_limits_but_not_content_filters(self):
        moderation_service._DUPLICATES.clear()
        moderation_service._FLOOD.clear()
        moderation_service._SLOWMODE.clear()
        settings = {"moderation_trusted_users": ["42"], "moderation_slowmode_seconds": 10}
        with patch.object(moderation_service, "_admin", return_value=False), patch("database.get_group_settings", return_value=settings), patch("vip_security_service.custom_violation", return_value=None), patch.object(moderation_service.time, "monotonic", side_effect=[100.0, 104.0]):
            self.assertFalse(moderation_service.moderate_group_content(self.bot, self.msg(42, 1, "پیام یکسان")))
            self.assertFalse(moderation_service.moderate_group_content(self.bot, self.msg(42, 2, "پیام یکسان")))
        link_message = self.msg(42, 3, "https://unsafe.example")
        with patch.object(moderation_service, "_admin", return_value=False), patch("database.get_group_settings", return_value=settings), patch("vip_security_service.custom_violation", return_value=None), patch.object(moderation_service, "_remove_message", return_value=True), patch.object(moderation_service, "_record_moderation_event"), patch.object(moderation_service, "_security_notice"):
            self.assertTrue(moderation_service.moderate_group_content(self.bot, link_message))

    def test_profanity_is_deleted_silently_for_owner_admin_and_bot_sender(self):
        cases = [
            self.msg(1, 801, "احمق"),
            self.msg(2, 802, "بی‌شعور"),
            self.msg(999, 803, "کثافت"),
        ]
        for message in cases:
            with patch.object(moderation_service, "_admin", return_value=True), \
                 patch.object(moderation_service, "_record_moderation_event"), \
                 patch.object(moderation_service, "_record_auto_violation") as strikes:
                self.assertTrue(moderation_service.remove_profanity_silently(self.bot, message))
                strikes.assert_not_called()
        self.assertEqual(self.bot.deleted, [(-800, 801), (-800, 802), (-800, 803)])
        self.assertEqual(self.bot.sent, [])
        self.assertEqual(self.bot.restrictions, [])

    def test_fallback_profanity_path_never_mutes_or_sends_warning(self):
        message = self.msg(77, 804, "احمق")
        with patch("database.get_group_settings", return_value={"mg_auto_moderation_strikes": True}), \
             patch.object(moderation_service, "_admin", return_value=False), \
             patch.object(moderation_service, "_remove_message", return_value=True), \
             patch.object(moderation_service, "_record_moderation_event"), \
             patch.object(moderation_service, "_record_auto_violation") as strikes:
            self.assertTrue(moderation_service.moderate_group_content(self.bot, message))
        strikes.assert_not_called()
        self.assertEqual(self.bot.sent, [])
        self.assertEqual(self.bot.restrictions, [])
