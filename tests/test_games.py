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

    def test_number_and_tic_games_are_retired(self):
        for command in ("حدس عدد", "دوز", "چهار در یک ردیف", "حدس کلمه", "مسابقه", "تاس", "زنجیره کلمات"):
            with self.subTest(command=command):
                self.message["text"] = command
                self.assertTrue(games.start_game(self.bot, self.message))
                self.assertIn("از فهرست خارج شده", self.bot.sent[-1][1])


    def test_quiz_callback_marks_game_finished(self):
        game={"game_id":"abc123","chat_id":"-1001","kind":"quiz","state":"active",
              "data":{"question":"سؤال؟","options":["الف","ب","ج"],"answer":1,"scores":{}}}
        with patch.object(games,"_get",return_value=game), patch.object(games,"_save") as save:
            handled=games.handle_callback(self.bot,{"data":"gm:quiz:abc123:1","from":{"id":22},"id":"cb1"})
        self.assertTrue(handled)
        self.assertEqual(save.call_args.args[3],"finished")
        self.assertIn("پاسخ درست",self.bot.sent[-1][1])

    def test_simple_games_are_retired_from_public_menu(self):
        self.assertEqual(games.games_keyboard(), [])
        self.message["text"] = "دوز"
        with patch.object(games, "_active", return_value=None):
            self.assertTrue(games.start_game(self.bot, self.message))
        self.assertIn("از فهرست خارج شده", self.bot.sent[-1][1])

    def test_only_creator_or_group_admin_can_cancel_board_game(self):
        board_game = {
            "game_id": "board1", "kind": "ludo", "data": {"creator": "11", "players": [{"id": "11"}]}
        }
        self.message["text"] = "لغو بازی"
        with patch.object(games, "_active", return_value=None), \
             patch("extended_games._active", return_value=None), \
             patch("advanced_board_games._active", return_value=board_game), \
             patch("advanced_board_games._save") as save, \
             patch("moderation_service.is_group_admin", return_value=False):
            self.message["from"] = {"id": 22}
            self.assertTrue(games.start_game(self.bot, self.message))
            save.assert_not_called()
            self.assertIn("فقط سازنده بازی یا مدیر گروه", self.bot.sent[-1][1])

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
