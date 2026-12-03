import os
import tempfile
import unittest
import database
from global_platform import (
    init_platform_db, create_ticket, ticket_reply, save_knowledge,
    search_knowledge, save_config_version, create_form, submit_form,
    customer_set, platform_snapshot,
)

class GlobalPlatformTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.old=database.DB_PATH
        database.DB_PATH=os.path.join(self.temp.name,"platform.sqlite3")
        database.init_db()
        init_platform_db()

    def tearDown(self):
        database.DB_PATH=self.old
        self.temp.cleanup()

    def test_ticket_thread_and_audit(self):
        ticket=create_ticket("u1","g1","پشتیبانی","مشکل پنل")
        ticket_reply(ticket,"owner","در حال بررسی","closed")
        with database.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM mgp_ticket_messages WHERE ticket_id=?",(ticket,)).fetchone()[0],2)
            self.assertEqual(db.execute("SELECT status FROM mgp_tickets WHERE id=?",(ticket,)).fetchone()[0],"closed")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM mgp_audit").fetchone()[0],2)

    def test_knowledge_and_config_version(self):
        save_knowledge("g1","قوانین گروه","لینک ممنوع است")
        self.assertEqual(search_knowledge("g1","قوانین")[0]["answer"],"لینک ممنوع است")
        self.assertEqual(save_config_version("g1","owner",{"welcome":True}),1)

    def test_form_submission_and_customer_status(self):
        form=create_form("g1","فرم عضویت",{"fields":["name"]})
        submit_form(form,"u1",{"name":"Ali"})
        customer_set("u1","suspended","basic","در انتظار بررسی")
        snap=platform_snapshot()
        self.assertEqual(snap["mgp_forms"],1)
        self.assertEqual(snap["mgp_customers"],1)

    def test_invalid_or_disabled_form_rejected(self):
        with self.assertRaises(ValueError):
            submit_form(999,"u1",{"x":1})

if __name__=="__main__":
    unittest.main()
