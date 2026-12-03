import unittest
from unittest.mock import patch
import games


class FakeBot:
    def __init__(self):
        self.sent=[]
        self.answers=[]
    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id,text,kwargs))
        return {"message_id":len(self.sent)}
    def answer_callback(self, callback_id, text=""):
        self.answers.append((callback_id,text))


class GamesTests(unittest.TestCase):
    def setUp(self):
        self.bot=FakeBot()
        self.message={"chat":{"id":-1001,"type":"supergroup"},"from":{"id":11,"first_name":"Tester"},"text":"حدس عدد"}
        self.saved=[]
        self.trial=patch("moderation_service.ensure_group_trial",return_value=True)
        self.trial.start()
        self.addCleanup(self.trial.stop)

    def test_number_game_starts_and_persists(self):
        with patch.object(games,"_active",return_value=None), patch.object(games,"_save",side_effect=lambda *a:self.saved.append(a)):
            self.assertTrue(games.start_game(self.bot,self.message))
        self.assertEqual(self.saved[0][2],"number")
        self.assertEqual(self.saved[0][3],"active")
        self.assertIn("بین ۱ تا ۵۰",self.bot.sent[0][1])

    def test_tic_tac_toe_creates_join_button(self):
        self.message["text"]="دوز"
        with patch.object(games,"_active",return_value=None), patch.object(games,"_save",side_effect=lambda *a:self.saved.append(a)):
            self.assertTrue(games.start_game(self.bot,self.message))
        self.assertEqual(self.saved[0][2],"tic")
        markup=self.bot.sent[0][2]["reply_markup"]["inline_keyboard"]
        self.assertTrue(any("gm:join:" in button["callback_data"] for row in markup for button in row))

    def test_quiz_callback_marks_game_finished(self):
        game={"game_id":"abc123","chat_id":"-1001","kind":"quiz","state":"active",
              "data":{"question":"سؤال؟","options":["الف","ب","ج"],"answer":1,"scores":{}}}
        with patch.object(games,"_get",return_value=game), patch.object(games,"_save") as save:
            handled=games.handle_callback(self.bot,{"data":"gm:quiz:abc123:1","from":{"id":22},"id":"cb1"})
        self.assertTrue(handled)
        self.assertEqual(save.call_args.args[3],"finished")
        self.assertIn("پاسخ درست",self.bot.sent[-1][1])

    def test_catalog_only_titles_are_not_advertised_as_playable(self):
        menu=games.games_menu()
        self.assertIn("بازی‌های قابل اجرا",menu)
        self.assertNotIn("🃏 حکم",menu)
        self.assertNotIn("🎭 پانتومیم",menu)


if __name__=="__main__":
    unittest.main()
