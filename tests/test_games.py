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

    def test_games_menu_has_clickable_buttons_for_real_games(self):
        menu=games.games_menu()
        keyboard=games.games_keyboard()
        self.assertIn("مرکز بازی‌های MASIH GUARD",menu)
        callbacks=[button["callback_data"] for row in keyboard for button in row]
        for kind in ("tic","number","word","quiz","chain","dice"):
            self.assertIn("gm:start:"+kind,callbacks)
        self.assertNotIn("gm:start:mafia",callbacks)
        labels=[button["text"] for row in keyboard for button in row]
        self.assertFalse(any("حکم" in label or "پانتومیم" in label for label in labels))

    def test_start_button_dispatches_game_in_group(self):
        callback={
            "data":"gm:start:tic",
            "id":"cb-start",
            "from":{"id":11,"first_name":"Tester"},
            "message":{"chat":{"id":-1001,"type":"supergroup"}},
        }
        with patch.object(games,"start_game",return_value=True) as start:
            self.assertTrue(games.handle_callback(self.bot,callback))
        self.assertEqual(start.call_args.args[1]["text"],"دوز")
        self.assertEqual(start.call_args.args[1]["chat"]["id"],-1001)



if __name__=="__main__":
    unittest.main()
