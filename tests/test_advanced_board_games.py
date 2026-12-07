import os
import tempfile
import unittest
from unittest.mock import patch

import advanced_board_games as board


class FakeBot:
    def __init__(self):
        self.sent = []
        self.answers = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": len(self.sent)}

    def answer_callback(self, callback_id, text=""):
        self.answers.append((callback_id, text))


class AdvancedBoardGamesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_patch = patch.object(board, "DB_PATH", os.path.join(self.temp.name, "games.sqlite3"))
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        self.addCleanup(self.temp.cleanup)
        self.bot = FakeBot()
        self.chat = {"id": -10022, "type": "supergroup", "title": "Test"}
        self.creator = {"id": 11, "first_name": "سازنده"}
        self.message = {"chat": self.chat, "from": self.creator}

    def callback(self, data, uid=11, name="بازیکن"):
        return {
            "id": "cb",
            "data": data,
            "from": {"id": uid, "first_name": name},
            "message": {"chat": self.chat},
        }

    def test_ludo_room_requires_two_players_and_creator_starts(self):
        with patch("moderation_service.ensure_group_trial", return_value=True), \
             patch("games._active", return_value=None), \
             patch("extended_games._active", return_value=None):
            self.assertTrue(board.start_game(self.bot, self.message, "ludo"))
        with board._db() as db:
            row = db.execute("SELECT game_id,state,data FROM mg_board_games").fetchone()
        gid = row["game_id"]
        self.assertEqual(row["state"], "lobby")
        self.assertTrue(board.handle_callback(self.bot, self.callback(f"xbg:begin:{gid}")))
        self.assertIn("دست‌کم دو بازیکن", self.bot.sent[-1][1])
        board.handle_callback(self.bot, self.callback(f"xbg:join:{gid}", uid=22))
        self.assertTrue(board.handle_callback(self.bot, self.callback(f"xbg:begin:{gid}")))
        with board._db() as db:
            state = db.execute("SELECT state FROM mg_board_games WHERE game_id=?", (gid,)).fetchone()[0]
        self.assertEqual(state, "active")

    def test_ludo_roll_six_offers_only_valid_piece_moves(self):
        gid = "ludo123"
        game = {
            "game_id": gid, "chat_id": str(self.chat["id"]), "kind": "ludo",
            "state": "active",
            "data": {
                "creator": "11", "players": [{"id": "11", "name": "A"}, {"id": "22", "name": "B"}],
                "turn": 0, "rolled": None, "positions": {"11": [-1, -1, 0, 57], "22": [-1, -1, -1, -1]},
                "six_streak": 0,
            },
        }
        with patch.object(board, "_get", return_value=game), \
             patch.object(board, "_save") as save, \
             patch.object(board.random, "randint", return_value=6):
            board.handle_callback(self.bot, self.callback(f"xbg:roll:{gid}"))
        buttons = self.bot.sent[-1][2]["reply_markup"]["inline_keyboard"]
        callbacks = [b["callback_data"] for row in buttons for b in row]
        self.assertEqual(callbacks, [f"xbg:move:{gid}:0", f"xbg:move:{gid}:1", f"xbg:move:{gid}:2"])
        self.assertEqual(save.call_args.args[4]["rolled"], 6)

    def test_ludo_uses_player_specific_track_and_captures_opponent(self):
        self.assertEqual(board._global_track(0, 13), 13)
        self.assertEqual(board._global_track(1, 0), 13)
        gid = "capture1"
        game = {
            "game_id": gid, "chat_id": str(self.chat["id"]), "kind": "ludo",
            "state": "active",
            "data": {
                "creator": "11", "players": [{"id": "11", "name": "A"}, {"id": "22", "name": "B"}],
                "turn": 0, "rolled": 1, "positions": {"11": [13, -1, -1, -1], "22": [1, -1, -1, -1]},
                "six_streak": 0,
            },
        }
        with patch.object(board, "_get", return_value=game), patch.object(board, "_save"):
            board.handle_callback(self.bot, self.callback(f"xbg:move:{gid}:0"))
        self.assertEqual(game["data"]["positions"]["11"][0], 14)
        self.assertEqual(game["data"]["positions"]["22"][0], -1)

    def test_third_consecutive_six_skips_turn(self):
        gid = "sixsix"
        game = {
            "game_id": gid, "chat_id": str(self.chat["id"]), "kind": "ludo",
            "state": "active",
            "data": {
                "creator": "11", "players": [{"id": "11", "name": "A"}, {"id": "22", "name": "B"}],
                "turn": 0, "rolled": None, "positions": {"11": [-1]*4, "22": [-1]*4},
                "six_streak": 2,
            },
        }
        with patch.object(board, "_get", return_value=game), patch.object(board, "_save"), \
             patch.object(board.random, "randint", return_value=6):
            board.handle_callback(self.bot, self.callback(f"xbg:roll:{gid}"))
        self.assertEqual(game["data"]["turn"], 1)
        self.assertIsNone(game["data"]["rolled"])
        self.assertEqual(game["data"]["six_streak"], 0)
        self.assertIn("سه بار پیاپی", self.bot.sent[-1][1])

    def test_snakes_ladder_applies_ladder_and_turn_rotation(self):
        gid = "snake123"
        game = {
            "game_id": gid, "chat_id": str(self.chat["id"]), "kind": "snakes",
            "state": "active",
            "data": {
                "creator": "11", "players": [{"id": "11", "name": "A"}, {"id": "22", "name": "B"}],
                "turn": 0, "rolled": None, "positions": {"11": 0, "22": 0},
                "six_streak": 0,
            },
        }
        with patch.object(board, "_get", return_value=game), patch.object(board, "_save"), \
             patch.object(board.random, "randint", return_value=4):
            board.handle_callback(self.bot, self.callback(f"xbg:roll:{gid}"))
        self.assertEqual(game["data"]["positions"]["11"], 14)
        self.assertEqual(game["data"]["turn"], 1)
        self.assertIn("4 به 14", self.bot.sent[-1][1])

    def test_non_current_player_cannot_roll(self):
        gid = "turntest"
        game = {
            "game_id": gid, "chat_id": str(self.chat["id"]), "kind": "snakes",
            "state": "active",
            "data": {
                "creator": "11", "players": [{"id": "11", "name": "A"}, {"id": "22", "name": "B"}],
                "turn": 0, "rolled": None, "positions": {"11": 0, "22": 0},
            },
        }
        with patch.object(board, "_get", return_value=game), patch.object(board, "_save") as save:
            board.handle_callback(self.bot, self.callback(f"xbg:roll:{gid}", uid=22))
        save.assert_not_called()
        self.assertIn("نوبت شما نیست", self.bot.sent[-1][1])

    def test_six_without_a_legal_move_resets_streak_for_next_player(self):
        gid = "sixnomove"
        game = {
            "game_id": gid, "chat_id": str(self.chat["id"]), "kind": "ludo",
            "state": "active", "updated": 1,
            "data": {
                "creator": "11", "players": [{"id": "11", "name": "A"}, {"id": "22", "name": "B"}],
                "turn": 0, "rolled": None, "positions": {"11": [56, 57, 57, 57], "22": [57, 57, 57, 57]},
                "six_streak": 1,
            },
        }
        with patch.object(board, "_get", return_value=game), patch.object(board, "_save"), \
             patch.object(board.random, "randint", return_value=6):
            board.handle_callback(self.bot, self.callback(f"xbg:roll:{gid}"))
        self.assertEqual(game["data"]["six_streak"], 0)
        self.assertEqual(game["data"]["turn"], 1)

    def test_stale_game_callbacks_expire_after_six_hours(self):
        gid = "stale123"
        game = {
            "game_id": gid, "chat_id": str(self.chat["id"]), "kind": "snakes",
            "state": "active", "updated": 1,
            "data": {"creator": "11", "players": [{"id": "11", "name": "A"}],
                     "turn": 0, "rolled": None, "positions": {"11": 0}},
        }
        with patch.object(board, "_get", return_value=game), patch.object(board, "_save") as save:
            board.handle_callback(self.bot, self.callback(f"xbg:roll:{gid}"))
        self.assertEqual(save.call_args.args[3], "expired")
        self.assertIn("زمان این اتاق", self.bot.sent[-1][1])

    def test_game_catalog_contains_ludo_and_snakes(self):
        callbacks = [b["callback_data"] for row in board.keyboard() for b in row]
        self.assertIn("xbg:start:ludo", callbacks)
        self.assertIn("xbg:start:snakes", callbacks)


if __name__ == "__main__":
    unittest.main()
