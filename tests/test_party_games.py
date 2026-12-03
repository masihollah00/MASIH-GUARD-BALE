import json
import unittest

from miniapp_service import parse_game_launch, PARTY_GAME_COMMANDS, MAFIA_GAME_COMMANDS
from party_games import _c4_result


class PartyGameTests(unittest.TestCase):
    def test_four_party_games_are_allowlisted(self):
        self.assertEqual(len(PARTY_GAME_COMMANDS), 4)
        for game_id in PARTY_GAME_COMMANDS:
            engine, command, parsed = parse_game_launch(
                json.dumps({"action": "launch_game", "game": game_id})
            )
            self.assertEqual(engine, "party")
            self.assertEqual(parsed, game_id)
            self.assertTrue(command)

    def test_mafia_is_a_separate_admin_gated_engine(self):
        self.assertEqual(MAFIA_GAME_COMMANDS, {"mafia": "/mafia"})
        engine, command, parsed = parse_game_launch(
            json.dumps({"action": "launch_game", "game": "mafia"})
        )
        self.assertEqual((engine, command, parsed), ("mafia", "/mafia", "mafia"))

    def test_connect_four_detects_horizontal_vertical_and_diagonal_wins(self):
        horizontal = [0] * 42
        horizontal[35:39] = [1, 1, 1, 1]
        self.assertTrue(_c4_result(horizontal, 1))

        vertical = [0] * 42
        for row in range(2, 6):
            vertical[row * 7 + 3] = 2
        self.assertTrue(_c4_result(vertical, 2))

        diagonal = [0] * 42
        for offset in range(4):
            diagonal[(2 + offset) * 7 + (offset + 1)] = 1
        self.assertTrue(_c4_result(diagonal, 1))

    def test_unknown_party_game_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_game_launch('{"action":"launch_game","game":"roulette"}')


if __name__ == "__main__":
    unittest.main()
