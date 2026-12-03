import os
import tempfile
import unittest
from unittest.mock import patch
import extended_games


class FakeBot:
    def __init__(self):
        self.sent=[]
        self.answers=[]
        self.audio=[]
        self.video=[]
    def send_message(self,chat_id,text,**kwargs):
        self.sent.append((chat_id,text,kwargs))
        return {"message_id":len(self.sent)}
    def answer_callback(self,callback_id,text=""):
        self.answers.append((callback_id,text))
    def send_audio(self,chat_id,audio,caption="",**kwargs):
        self.audio.append((chat_id,audio,caption))
    def send_video(self,chat_id,video,caption="",**kwargs):
        self.video.append((chat_id,video,caption))


class ExtendedGamesTests(unittest.TestCase):
    def setUp(self):
        self.bot=FakeBot()
        self.msg={"chat":{"id":-2002,"type":"supergroup"},
                  "from":{"id":11,"first_name":"بازیکن"},"text":"حکم"}
        self.saved=[]
        self.trial=patch("moderation_service.ensure_group_trial",return_value=True)
        self.trial.start()
        self.addCleanup(self.trial.stop)

    def test_hokm_creates_four_player_lobby(self):
        with patch.object(extended_games,"_active",return_value=None), patch.object(extended_games,"_save",side_effect=lambda *a:self.saved.append(a)):
            self.assertTrue(extended_games.start_game(self.bot,self.msg))
        self.assertEqual(self.saved[0][2],"hokm")
        self.assertEqual(self.saved[0][3],"lobby")
        buttons=self.bot.sent[0][2]["reply_markup"]["inline_keyboard"]
        self.assertEqual(buttons[0][0]["callback_data"],"xg:hkjoin:"+self.saved[0][0])

    def test_pantomime_word_is_sent_privately(self):
        self.msg["text"]="پانتومیم"
        with patch.object(extended_games,"_active",return_value=None), patch.object(extended_games,"_save",side_effect=lambda *a:self.saved.append(a)), patch.object(extended_games.random,"choice",return_value="کتاب"):
            self.assertTrue(extended_games.start_game(self.bot,self.msg))
        self.assertEqual(self.bot.sent[0][0],"11")
        self.assertIn("کتاب",self.bot.sent[0][1])
        self.assertEqual(self.bot.sent[1][0],-2002)

    def test_family_answers_are_parsed_and_scored_on_finish(self):
        game={"game_id":"abc","chat_id":"-2002","kind":"family","state":"active",
              "data":{"host":"11","letter":"س","answers":{},"round":1}}
        self.msg["text"]="اسم: سارا | شهر: ساری | غذا: سوپ"
        with patch.object(extended_games,"_active",return_value=game), patch.object(extended_games,"_save") as save:
            self.assertTrue(extended_games.handle_message(self.bot,self.msg))
        self.assertEqual(save.call_args.args[3],"active")
        self.assertEqual(save.call_args.args[4]["answers"]["11"]["اسم"],"سارا")

    def test_drawing_callback_toggles_selected_pixel(self):
        game={"game_id":"draw123","chat_id":"-2002","kind":"draw","state":"active",
              "data":{"artist":"11","artist_name":"بازیکن","cells":[0]*25}}
        callback={"data":"xg:pixel:draw123:7","id":"cb","from":{"id":11}}
        with patch.object(extended_games,"_get",return_value=game), patch.object(extended_games,"_save") as save:
            self.assertTrue(extended_games.handle_callback(self.bot,callback))
        self.assertEqual(save.call_args.args[4]["cells"][7],1)

    def test_advanced_game_buttons_exist(self):
        callbacks=[b["callback_data"] for row in extended_games.keyboard() for b in row]
        for kind in ("hokm","panto","draw","family"):
            self.assertIn("xg:start:"+kind,callbacks)


if __name__=="__main__":
    unittest.main()
