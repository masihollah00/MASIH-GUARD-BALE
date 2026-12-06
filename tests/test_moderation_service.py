import unittest
from unittest.mock import patch
import moderation_service
from font_service import font_variants


class FakeBot:
    def __init__(self):self.deleted=[];self.sent=[]
    def delete_message(self,chat_id,message_id):self.deleted.append((chat_id,message_id));return True
    def send_message(self,chat_id,text,**kwargs):self.sent.append((chat_id,text,kwargs));return True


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

    def test_slash_command_bursts_are_rate_limited(self):
        for index in range(8):
            message=self.msg(9,index+1,f"/fake{index}")
            self.assertFalse(moderation_service.moderate_group_content(self.bot,message))
        ninth=self.msg(9,9,"/fake9")
        self.assertTrue(moderation_service.moderate_group_content(self.bot,ninth))
        self.assertIn((-800,9),self.bot.deleted)

    def test_200_font_outputs_are_unique(self):
        variants=font_variants("Masih Hackring")
        self.assertEqual(len(variants),200)
        self.assertEqual(len({value for _,value in variants}),200)


if __name__=="__main__":
    unittest.main()
