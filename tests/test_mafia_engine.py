import unittest
from unittest.mock import patch
import mafia_engine


class FakeBot:
    def __init__(self): self.sent=[]
    def answer_callback(self,*args,**kwargs): return True
    def send_message(self,chat_id,text,**kwargs): self.sent.append((chat_id,text,kwargs))


class MafiaTests(unittest.TestCase):
    def test_role_deal_matches_supported_room_sizes(self):
        for size,expected_mafia in ((6,1),(8,2),(10,3)):
            room={"capacity":size,"players":[{"id":str(i),"name":str(i)} for i in range(size)]}
            roles=mafia_engine._role_deal(room)
            self.assertEqual(len(roles),size)
            self.assertEqual(list(roles.values()).count("mafia"),expected_mafia)
            self.assertEqual(list(roles.values()).count("doctor"),1)
            self.assertEqual(list(roles.values()).count("detective"),1)

    def test_replay_button_does_not_bypass_group_admin_check(self):
        bot=FakeBot()
        callback={"data":"mf:new","id":"cb","from":{"id":55},
                  "message":{"chat":{"id":-4004,"type":"supergroup"}}}
        with patch.object(mafia_engine,"access_status",return_value=(True,None)), \
             patch.object(mafia_engine,"_can_manage_mafia",return_value=False), \
             patch.object(mafia_engine,"create_lobby") as create:
            self.assertTrue(mafia_engine.handle_callback(bot,callback))
        create.assert_not_called()
        self.assertIn("فقط",bot.sent[-1][1])

    def test_private_mafia_command_is_rejected(self):
        bot=FakeBot()
        message={"chat":{"id":55,"type":"private"},"from":{"id":55},"text":"/mafia"}
        self.assertTrue(mafia_engine.handle_message(bot,message))
        self.assertIn("فقط داخل گروه",bot.sent[-1][1])


if __name__=="__main__":
    unittest.main()
