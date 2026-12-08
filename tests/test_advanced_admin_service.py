import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import database
from advanced_admin_service import handle_advanced_group_message, _ensure

class FakeBot:
    def __init__(self): self.sent=[]
    def send_message(self, chat_id, text, **kwargs): self.sent.append((chat_id,text,kwargs)); return {"message_id":1}

class AdvancedAdminTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.patch=patch("database.DB_PATH",Path(self.temp.name)/"test.sqlite3")
        self.patch.start()
        database.init_db()
        _ensure()
        with database.connect() as db:
            db.execute("""CREATE TABLE mg_group_members(
                chat_id TEXT NOT NULL,user_id TEXT NOT NULL,first_name TEXT DEFAULT '',
                username TEXT DEFAULT '',joined_at TEXT,last_seen TEXT NOT NULL,
                message_count INTEGER NOT NULL DEFAULT 0,last_xp_at TEXT,
                PRIMARY KEY(chat_id,user_id))""")
            db.execute("""CREATE TABLE mg_group_message_events(
                chat_id TEXT NOT NULL,message_id TEXT NOT NULL,user_id TEXT NOT NULL,event_at TEXT NOT NULL,
                PRIMARY KEY(chat_id,message_id))""")
            db.execute("INSERT INTO mg_group_members(chat_id,user_id,first_name,last_seen,message_count) VALUES(?,?,?,?,?)",
                       ("-100","7","Member","2026-12-07T00:00:00+00:00",30))
        self.bot=FakeBot()
        self.msg={"chat":{"id":-100,"type":"supergroup"},"from":{"id":7},"text":""}
    def tearDown(self):
        self.patch.stop(); self.temp.cleanup()
    @patch("advanced_admin_service.is_group_admin",return_value=True)
    def test_admin_can_create_warning_by_reply(self,_admin):
        m=dict(self.msg,text="اخطار عضو رفتار نامناسب",reply_to_message={"from":{"id":8,"first_name":"Target"}})
        self.assertTrue(handle_advanced_group_message(self.bot,m))
        with database.connect() as db:
            row=db.execute("SELECT user_id,reason FROM mg_group_warnings").fetchone()
        self.assertEqual(row["user_id"],"8")
        self.assertEqual(row["reason"],"رفتار نامناسب")
    def test_member_can_submit_appeal(self):
        with database.connect() as db:
            db.execute("INSERT INTO mg_group_warnings(chat_id,user_id,actor_id,reason,created_at) VALUES(?,?,?,?,?)",
                       ("-100","7","9","test","2026-12-07T00:00:00+00:00"))
        m=dict(self.msg,text="اعتراض به اخطار توضیحات کامل من")
        self.assertTrue(handle_advanced_group_message(self.bot,m))
        with database.connect() as db:
            row=db.execute("SELECT user_id,status FROM mg_group_appeals").fetchone()
        self.assertEqual(row["user_id"],"7"); self.assertEqual(row["status"],"open")
    @patch("advanced_admin_service.is_group_admin",return_value=True)
    def test_admin_dashboard_uses_group_metrics(self,_admin):
        m=dict(self.msg,text="آمار مدیریتی گروه")
        self.assertTrue(handle_advanced_group_message(self.bot,m))
        self.assertIn("داشبورد مدیریتی گروه",self.bot.sent[-1][1])
    @patch("advanced_admin_service.is_group_admin",return_value=True)
    def test_security_setting_change_is_audited(self,_admin):
        database.set_group_settings("-100", {"welcome_enabled": True})
        m=dict(self.msg,text="تنظیم امنیت خوشامد خاموش")
        self.assertTrue(handle_advanced_group_message(self.bot,m))
        with database.connect() as db:
            row=db.execute("SELECT actor_id,action,detail FROM audit_logs WHERE action='group_setting_changed'").fetchone()
        self.assertEqual(row["actor_id"],"7")
        self.assertIn("chat_id=-100",row["detail"])
        self.assertIn("key=welcome_enabled",row["detail"])
        self.assertIn("new=0",row["detail"])

    @patch("advanced_admin_service.is_group_admin",return_value=False)
    def test_non_admin_cannot_access_admin_commands(self,_admin):
        self.assertTrue(handle_advanced_group_message(self.bot,dict(self.msg,text="اعضای غیرفعال")))
        self.assertIn("فقط برای مدیر",self.bot.sent[-1][1])

if __name__=="__main__": unittest.main()
