import unittest

import free_arcade


class RetiredArcadeTests(unittest.TestCase):
    def test_legacy_arcade_catalog_is_disabled(self):
        self.assertEqual(free_arcade.GAMES if hasattr(free_arcade, "GAMES") else [], [])
        self.assertEqual(free_arcade.keyboard(), [])
        self.assertIn("غیرفعال", free_arcade.menu_text())

    def test_legacy_arcade_launch_is_rejected(self):
        message = {"chat": {"id": -100, "type": "supergroup"}, "from": {"id": 55}}
        for game_id in ("blackjack", "poker", "roulette", "baccarat", "craps", "slots"):
            with self.subTest(game_id=game_id):
                self.assertFalse(free_arcade.launch_game(None, message, game_id))

    def test_old_arcade_callbacks_are_not_handled(self):
        self.assertFalse(free_arcade.handle_callback(None, {"data": "arc:new:roulette"}))


if __name__ == "__main__":
    unittest.main()
