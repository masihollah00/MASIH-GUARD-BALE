import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import member_reports

class FakeBot:
    def __init__(self): self.sent=[]
    def send_message(self, chat_id, text, **kwargs): self.sent.append((chat_id,text,kwargs)); return True

class MemberReportTests(unittest.TestCase):
    def setUp(self):
        self.bot=FakeBot()
        self.msg={"chat":{"id":-800,"type":"supergroup"},"from":{"id":7,"first_name":"Reporter"},"text":"گزارش","reply_to_message":{"message_id":44,"from":{"id":8,"first_name":"Target"}}}
        self.tmp=tempfile.TemporaryDirectory()
        self.patch=patch("database.DB_PATH", Path(self.tmp.name)/"reports.sqlite3")
        self.patch.start()
    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()
    def test_member_can_report_reply_and_duplicate_is_deduplicated(self):
        self.assertTrue(member_reports.handle_member_report_message(self.bot,self.msg))
        self.assertIn("ثبت شد",self.bot.sent[-1][1])
        self.assertTrue(member_reports.handle_member_report_message(self.bot,self.msg))
        self.assertIn("قبلاً گزارش",self.bot.sent[-1][1])
        with member_reports.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM mg_member_reports").fetchone()[0],1)
    def test_report_requires_reply_and_rejects_self_report(self):
        self.msg.pop("reply_to_message")
        member_reports.handle_member_report_message(self.bot,self.msg)
        self.assertIn("ریپلای",self.bot.sent[-1][1])
        self.msg["reply_to_message"]={"message_id":45,"from":{"id":7}}
        member_reports.handle_member_report_message(self.bot,self.msg)
        self.assertIn("پیام خودتان",self.bot.sent[-1][1])
    def test_report_queue_and_close_are_admin_only_and_group_scoped(self):
        with patch.object(member_reports,"is_group_admin",return_value=True):
            member_reports.handle_member_report_message(self.bot,self.msg)
            self.msg["text"]="گزارش‌های باز"
            member_reports.handle_member_report_message(self.bot,self.msg)
            self.assertIn("#1",self.bot.sent[-1][1])
            self.msg["text"]="بستن گزارش 1"
            member_reports.handle_member_report_message(self.bot,self.msg)
            self.assertIn("بسته شد",self.bot.sent[-1][1])
        with patch.object(member_reports,"is_group_admin",return_value=False):
            self.msg["text"]="گزارش‌های باز"
            member_reports.handle_member_report_message(self.bot,self.msg)
            self.assertIn("فقط برای مدیران",self.bot.sent[-1][1])
    def test_report_rate_limit_is_five_per_hour(self):
        for i in range(5):
            self.msg["reply_to_message"]={"message_id":50+i,"from":{"id":8}}
            member_reports.handle_member_report_message(self.bot,self.msg)
        self.msg["reply_to_message"]={"message_id":99,"from":{"id":8}}
        member_reports.handle_member_report_message(self.bot,self.msg)
        self.assertIn("سقف ثبت گزارش",self.bot.sent[-1][1])
