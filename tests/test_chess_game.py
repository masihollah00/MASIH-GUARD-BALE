import os
import tempfile
import unittest
from unittest.mock import patch

import chess_game as game


class FakeBot:
    def __init__(self):
        self.sent = []
        self.answers = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": len(self.sent)}

    def answer_callback(self, callback_id, text=""):
        self.answers.append((callback_id, text))


class ChessGameTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch.object(game, "DB_PATH", os.path.join(self.temp.name, "chess.sqlite"))
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.addCleanup(self.temp.cleanup)
        self.bot = FakeBot()
        self.chat = {"id": -100, "type": "supergroup", "title": "Test"}

    def callback(self, data, uid=1, name="بازیکن"):
        return {"id": "cb", "data": data, "from": {"id": uid, "first_name": name},
                "message": {"chat": self.chat}}

    def message(self, uid, text):
        return {"chat": self.chat, "from": {"id": uid, "first_name": f"P{uid}"}, "text": text}

    def create_active_game(self):
        with patch("moderation_service.ensure_group_trial", return_value=True), \
             patch("games._active", return_value=None), \
             patch("extended_games._active", return_value=None), \
             patch("advanced_board_games._active", return_value=None), \
             patch("battleship_game._active", return_value=None):
            game.start_game(self.bot, self.message(1, "شطرنج"))
        with game._db() as db:
            gid = db.execute("SELECT game_id FROM mg_chess_games").fetchone()[0]
        game.handle_callback(self.bot, self.callback(f"chessg:join:{gid}", uid=2, name="B"))
        game.handle_callback(self.bot, self.callback(f"chessg:begin:{gid}", uid=1))
        return gid

    def test_room_starts_with_two_players_and_standard_board(self):
        gid = self.create_active_game()
        saved = game._get(gid)
        self.assertEqual(saved["state"], "active")
        self.assertEqual(len(saved["data"]["players"]), 2)
        self.assertIn("rnbqkbnr", saved["data"]["fen"])
        self.assertIn("a  b  c  d  e  f  g  h", self.bot.sent[-1][1])

    def test_legal_moves_update_turn_and_illegal_moves_are_rejected(self):
        gid = self.create_active_game()
        game.handle_message(self.bot, self.message(1, "حرکت e2 e4"))
        saved = game._get(gid)
        self.assertIn(" e3 ", saved["data"]["fen"])
        self.assertIn("nوبت", self.bot.sent[-1][1].lower().replace("نوبت", "nوبت"))
        old_fen = saved["data"]["fen"]
        game.handle_message(self.bot, self.message(2, "حرکت e7 e4"))
        self.assertEqual(game._get(gid)["data"]["fen"], old_fen)
        self.assertIn("مجاز نیست", self.bot.sent[-1][1])

    def test_fools_mate_finishes_and_attributes_black_as_winner(self):
        gid = self.create_active_game()
        for uid, move in ((1, "e2 e4"), (2, "e7 e5"), (1, "f2 f3"), (2, "d8 h4")):
            game.handle_message(self.bot, self.message(uid, "حرکت " + move))
        saved = game._get(gid)
        self.assertEqual(saved["state"], "finished")
        self.assertIn("P2", self.bot.sent[-1][1])
        self.assertIn("مات", self.bot.sent[-1][1])

    def test_draw_requires_other_player_acceptance(self):
        gid = self.create_active_game()
        game.handle_message(self.bot, self.message(1, "پیشنهاد تساوی شطرنج"))
        self.assertEqual(game._get(gid)["data"]["draw_offer"], "1")
        game.handle_message(self.bot, self.message(1, "قبول تساوی شطرنج"))
        self.assertEqual(game._get(gid)["state"], "active")
        game.handle_message(self.bot, self.message(2, "قبول تساوی شطرنج"))
        self.assertEqual(game._get(gid)["state"], "finished")

    def test_non_player_cannot_change_game(self):
        gid = self.create_active_game()
        before = game._get(gid)["data"]["fen"]
        game.handle_message(self.bot, self.message(99, "حرکت e2 e4"))
        self.assertEqual(game._get(gid)["data"]["fen"], before)
        self.assertIn("فقط برای دو بازیکن", self.bot.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
