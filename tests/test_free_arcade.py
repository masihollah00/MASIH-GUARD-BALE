import os
import tempfile
import unittest
from unittest.mock import patch

import free_arcade


class FakeBot:
    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": len(self.sent)}


class FreeArcadeLaunchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path_patch = patch.object(free_arcade, "DB_PATH", os.path.join(self.temp.name, "arcade.sqlite3"))
        self.path_patch.start()
        self.bot = FakeBot()
        self.message = {
            "chat": {"id": -100, "type": "supergroup"},
            "from": {"id": 55, "first_name": "Player"},
        }

    def tearDown(self):
        self.path_patch.stop()
        self.temp.cleanup()

    def test_all_ten_games_are_listed_and_launchable(self):
        self.assertEqual(len(free_arcade.GAMES), 10)
        for game_id, *_ in free_arcade.GAMES:
            with self.subTest(game_id=game_id):
                self.assertTrue(free_arcade.launch_game(self.bot, self.message, game_id))
        self.assertEqual(len(self.bot.sent), 10)
        with free_arcade._db() as db:
            count = db.execute("SELECT COUNT(*) FROM mg_arcade_rounds").fetchone()[0]
        self.assertEqual(count, 10)

    def test_rejects_unknown_game(self):
        with self.assertRaises(ValueError):
            free_arcade.launch_game(self.bot, self.message, "roulette_with_money")

    def test_private_chat_does_not_launch_group_round(self):
        message = dict(self.message)
        message["chat"] = {"id": 55, "type": "private"}
        self.assertFalse(free_arcade.launch_game(self.bot, message, "blackjack"))
        self.assertEqual(self.bot.sent, [])


if __name__ == "__main__":
    unittest.main()
