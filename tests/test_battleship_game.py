import os
import tempfile
import unittest
from unittest.mock import patch

import battleship_game as game


class FakeBot:
    def __init__(self):
        self.sent = []
        self.answers = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": len(self.sent)}

    def answer_callback(self, callback_id, text=""):
        self.answers.append((callback_id, text))


class BattleshipTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch.object(game, "DB_PATH", os.path.join(self.temp.name, "test.sqlite"))
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.addCleanup(self.temp.cleanup)
        self.bot = FakeBot()
        self.chat = {"id": -100, "type": "supergroup", "title": "Test"}

    def callback(self, data, uid=1, name="فرمانده"):
        return {"id": "cb", "data": data, "from": {"id": uid, "first_name": name},
                "message": {"chat": self.chat}}

    def test_generated_fleet_has_seven_unique_cells(self):
        fleet = game._fleet()
        self.assertEqual(len(fleet), 7)
        self.assertEqual(len(set(fleet)), 7)
        self.assertTrue(all(0 <= cell < 25 for cell in fleet))

    def test_room_requires_two_players_and_creator_starts(self):
        message = {"chat": self.chat, "from": {"id": 1, "first_name": "A"}}
        with patch("moderation_service.ensure_group_trial", return_value=True), \
             patch("games._active", return_value=None), \
             patch("extended_games._active", return_value=None), \
             patch("advanced_board_games._active", return_value=None):
            game.start_game(self.bot, message)
        with game._db() as db:
            gid = db.execute("SELECT game_id FROM mg_battleship").fetchone()[0]
        game.handle_callback(self.bot, self.callback(f"bsh:begin:{gid}"))
        self.assertIn("دقیقاً دو فرمانده", self.bot.sent[-1][1])
        game.handle_callback(self.bot, self.callback(f"bsh:join:{gid}", uid=2, name="B"))
        game.handle_callback(self.bot, self.callback(f"bsh:begin:{gid}"))
        saved = game._get(gid)
        self.assertEqual(saved["state"], "active")
        self.assertEqual(len(saved["data"]["players"]), 2)
        self.assertEqual(len(saved["data"]["fleets"]["1"]), 7)
        buttons = self.bot.sent[-1][2]["reply_markup"]["inline_keyboard"]
        self.assertTrue(buttons[0][0]["callback_data"].startswith(f"bsh:fire:{gid}:"))

    def test_hit_keeps_turn_and_miss_passes_turn(self):
        gid = "battle123"
        data = {
            "creator": "1",
            "players": [{"id": "1", "name": "A"}, {"id": "2", "name": "B"}],
            "turn": 0, "fleets": {"1": [0, 1, 2, 3, 4, 5, 6], "2": [7, 8, 9, 10, 11, 12, 13]},
            "shots": {"1": [], "2": []}, "hits": {"1": [], "2": []},
        }
        game._save(gid, self.chat["id"], "active", data)
        game.handle_callback(self.bot, self.callback(f"bsh:fire:{gid}:7", uid=1))
        saved = game._get(gid)
        self.assertEqual(saved["data"]["turn"], 0)
        self.assertEqual(saved["data"]["hits"]["1"], [7])
        game.handle_callback(self.bot, self.callback(f"bsh:fire:{gid}:24", uid=1))
        saved = game._get(gid)
        self.assertEqual(saved["data"]["turn"], 1)
        self.assertEqual(saved["data"]["shots"]["1"], [7, 24])

    def test_wrong_player_cannot_fire(self):
        gid = "battle456"
        data = {
            "creator": "1",
            "players": [{"id": "1", "name": "A"}, {"id": "2", "name": "B"}],
            "turn": 0, "fleets": {"1": [0, 1, 2, 3, 4, 5, 6], "2": [7, 8, 9, 10, 11, 12, 13]},
            "shots": {"1": [], "2": []}, "hits": {"1": [], "2": []},
        }
        game._save(gid, self.chat["id"], "active", data)
        game.handle_callback(self.bot, self.callback(f"bsh:fire:{gid}:7", uid=2))
        self.assertEqual(game._get(gid)["data"]["shots"]["1"], [])
        self.assertIn("نوبت شما نیست", self.bot.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
