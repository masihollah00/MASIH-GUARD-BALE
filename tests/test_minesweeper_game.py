import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import minesweeper_game as game


class FakeBot:
    def __init__(self):
        self.sent=[]
        self.edits=[]
        self.answers=[]
    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id,text,kwargs))
        return {"message_id":len(self.sent)}
    def edit_message_text(self, chat_id, message_id, text, **kwargs):
        self.edits.append((chat_id, message_id, text, kwargs))
    def answer_callback(self, callback_id, text=""):
        self.answers.append((callback_id,text))


class MinesweeperTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"test.sqlite"
        self.path.touch()
        self.db_patch=patch.object(game,"DB_PATH",self.path)
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        self.addCleanup(self.temp.cleanup)
        self.bot=FakeBot()
        self.message={"chat":{"id":-1001,"type":"supergroup"},"from":{"id":77,"first_name":"Tester"}}

    def test_start_creates_persistent_game_and_safe_first_pick(self):
        with patch("moderation_service.ensure_group_trial",return_value=True):
            self.assertTrue(game.start_game(self.bot,self.message))
        keyboard=self.bot.sent[0][2]["reply_markup"]["inline_keyboard"]
        action=keyboard[0][0]["callback_data"]
        gid=action.split(":")[2]
        with patch.object(game.random,"sample",return_value=[1,2,3,4,5]):
            self.assertTrue(game.handle_callback(self.bot,{"id":"cb1","data":action,"from":{"id":77}}))
        saved=game._load(gid)
        self.assertTrue(saved["data"]["seen"][0])
        self.assertNotIn(0,saved["data"]["mines"])
        self.assertEqual(saved["data"]["safe"],1)

    def test_other_user_cannot_control_game(self):
        with patch("moderation_service.ensure_group_trial",return_value=True):
            game.start_game(self.bot,self.message)
        action=self.bot.sent[0][2]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        game.handle_callback(self.bot,{"id":"cb2","data":action,"from":{"id":99}})
        self.assertIn("سازنده",self.bot.answers[-1][1])

    def test_loss_never_changes_any_points(self):
        with patch("moderation_service.ensure_group_trial",return_value=True):
            game.start_game(self.bot,self.message)
        action=self.bot.sent[0][2]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        gid=action.split(":")[2]
        d=game._new_data()
        d["mines"]=[0]
        d["started"]=1
        game._save(gid,-1001,77,"active",d)
        game.handle_callback(self.bot,{"id":"cb3","data":action,"from":{"id":77}})
        self.assertIn("هیچ امتیازی کم نشد",self.bot.sent[-1][1])

    def test_safe_move_edits_existing_board_instead_of_sending_a_new_message(self):
        with patch("moderation_service.ensure_group_trial",return_value=True):
            game.start_game(self.bot,self.message)
        action=self.bot.sent[0][2]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        callback={
            "id":"cb-edit","data":action,"from":{"id":77},
            "message":{"message_id":501,"chat":{"id":-1001,"type":"supergroup"}}
        }
        with patch.object(game.random,"sample",return_value=[1,2,3,4,5]):
            self.assertTrue(game.handle_callback(self.bot,callback))
        self.assertEqual(len(self.bot.edits),1)
        self.assertEqual(self.bot.edits[0][1],501)
        self.assertEqual(len(self.bot.sent),1)
        self.assertEqual(self.bot.edits[0][3]["reply_markup"]["inline_keyboard"][0][0]["callback_data"].split(":")[1],"noop")

    def test_end_button_edits_existing_board(self):
        with patch("moderation_service.ensure_group_trial",return_value=True):
            game.start_game(self.bot,self.message)
        action=self.bot.sent[0][2]["reply_markup"]["inline_keyboard"][-1][0]["callback_data"]
        callback={
            "id":"cb-end","data":action,"from":{"id":77},
            "message":{"message_id":502,"chat":{"id":-1001,"type":"supergroup"}}
        }
        self.assertTrue(game.handle_callback(self.bot,callback))
        self.assertEqual(len(self.bot.edits),1)
        self.assertEqual(self.bot.edits[0][1],502)
        self.assertEqual(len(self.bot.sent),1)


if __name__ == "__main__":
    unittest.main()
