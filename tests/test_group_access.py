import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import group_access


class FakeBot:
    def __init__(self):
        self.sent=[]
        self.members={}
        self.channel={"id":-99,"type":"channel","username":"required_channel"}
    def get_chat_member(self,chat_id,user_id):
        value=self.members.get((str(chat_id),str(user_id)))
        if isinstance(value,Exception):raise value
        return value or {"status":"left"}
    def get_chat(self,chat_id):
        if str(chat_id) in ("@required_channel","-99"):return self.channel
        raise RuntimeError("not found")
    def send_message(self,chat_id,text,**kwargs):
        self.sent.append((chat_id,text,kwargs))
        return {"message_id":len(self.sent)}


class GroupAccessTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"test.sqlite3"
        self.patch=patch.object(group_access,"DB_PATH",self.path)
        self.patch.start();self.addCleanup(self.patch.stop);self.addCleanup(self.tmp.cleanup)
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TABLE groups(chat_id TEXT PRIMARY KEY,title TEXT NOT NULL DEFAULT '',
                owner_id TEXT NOT NULL DEFAULT '',settings_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,trial_started_at TEXT,trial_ends_at TEXT,access_until TEXT)""")
        self.bot=FakeBot()
        group_access._MEMBER_CACHE.clear()

    def test_admin_can_enable_join_requirement(self):
        self.bot.members[("-100","7")]={"status":"administrator"}
        msg={"chat":{"id":-100,"type":"supergroup"},"from":{"id":7},
             "text":"/setjoin @required_channel"}
        self.assertTrue(group_access.handle_admin_command(self.bot,msg))
        self.assertEqual(group_access._config(-100)["required_channel"],"@required_channel")

    def test_nested_admin_status_is_recognized(self):
        self.bot.members[("-100", "7")] = {"status": {"name": "administrator"}}
        self.assertIs(group_access._is_admin(self.bot, -100, 7), True)

    def test_non_member_is_blocked_with_join_button(self):
        group_access._save_config(-100,{"required_channel":"@required_channel"})
        msg={"chat":{"id":-100,"type":"supergroup"},"from":{"id":8},"text":"سلام"}
        self.assertTrue(group_access.check_member_access(self.bot,msg))
        self.assertIn("عضو شو",self.bot.sent[-1][1])

    def test_membership_api_error_fails_closed_without_claiming_user_is_not_member(self):
        group_access._save_config(-100,{"required_channel":"@required_channel"})
        self.bot.members[("@required_channel","8")]=RuntimeError("API down")
        msg={"chat":{"id":-100,"type":"supergroup"},"from":{"id":8},"text":"سلام"}
        self.assertTrue(group_access.check_member_access(self.bot,msg))
        self.assertIn("بررسی عضویت",self.bot.sent[-1][1])

    def test_group_role_api_error_does_not_bypass_configured_requirement(self):
        group_access._save_config(-100,{"required_channel":"@required_channel"})
        self.bot.members[("-100","8")]=RuntimeError("API down")
        msg={"chat":{"id":-100,"type":"supergroup"},"from":{"id":8},"text":"سلام"}
        self.assertTrue(group_access.check_member_access(self.bot,msg))
        self.assertIn("تأیید نقش",self.bot.sent[-1][1])

    def test_invite_requirement_counts_only_recorded_new_members(self):
        group_access._save_config(-100,{"required_invites":1})
        group_access.record_new_members({"chat":{"id":-100,"type":"supergroup"},
            "from":{"id":8},"new_chat_members":[{"id":44}]})
        msg={"chat":{"id":-100,"type":"supergroup"},"from":{"id":8},"text":"سلام"}
        self.assertFalse(group_access.check_member_access(self.bot,msg))

    def test_invite_requirement_blocks_until_invite_is_recorded(self):
        group_access._save_config(-100,{"required_invites":1})
        msg={"chat":{"id":-100,"type":"supergroup"},"from":{"id":8},"text":"سلام"}
        self.assertTrue(group_access.check_member_access(self.bot,msg))


if __name__=="__main__":
    unittest.main()
