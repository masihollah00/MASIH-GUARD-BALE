import os
import tempfile
import unittest
from unittest.mock import patch

import game_hub_service as hub


class GameHubTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path_patch = patch.object(hub, "DB_PATH", os.path.join(self.temp.name, "hub.sqlite3"))
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)
        self.addCleanup(self.temp.cleanup)
        hub.init_game_hub()

    def test_records_match_once_and_updates_rating(self):
        players = [{"id": "1", "name": "Alpha"}, {"id": "2", "name": "Beta"}]
        self.assertTrue(hub.record_match("m1", "chess", -100, players, ["1"]))
        self.assertFalse(hub.record_match("m1", "chess", -100, players, ["1"]))
        self.assertIn("Alpha", hub.profile_text("1"))
        self.assertIn("برد: 1", hub.profile_text("1"))
        self.assertIn("باخت: 1", hub.profile_text("2"))
        self.assertIn("Alpha", hub.leaderboard_text())

    def test_draw_updates_both_profiles_without_rating_penalty(self):
        players = [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}]
        self.assertTrue(hub.record_match("draw1", "chess", 1, players, draw=True))
        self.assertIn("مساوی: 1", hub.profile_text("a"))
        self.assertIn("رتبه: <b>1000</b>", hub.profile_text("a"))

    def test_per_game_leaderboard_aggregates_results(self):
        players = [{"id": "x", "name": "X"}, {"id": "y", "name": "Y"}]
        hub.record_match("chess-a", "chess", 1, players, ["x"])
        hub.record_match("chess-b", "chess", 1, players, ["y"])
        hub.record_match("ludo-a", "ludo", 1, players, ["x"])
        board = hub.leaderboard_text(game="chess")
        self.assertIn("رتبه‌بندی شطرنج", board)
        self.assertIn("X", board)
        self.assertIn("Y", board)
        self.assertNotIn("لودو", board)

    def test_team_match_records_all_winners(self):
        players = [{"id": str(i), "name": f"P{i}"} for i in range(4)]
        self.assertTrue(hub.record_match("hokm1", "hokm", 1, players, ["0", "2"]))
        self.assertIn("برد: 1", hub.profile_text("0"))
        self.assertIn("باخت: 1", hub.profile_text("1"))

    def test_invalid_or_duplicate_players_are_handled(self):
        self.assertFalse(hub.record_match("bad", "chess", 1, [{"id": "1", "name": "A"}], ["1"]))
        self.assertFalse(hub.record_match("bad2", "chess", 1,
            [{"id": "1", "name": "A"}, {"id": "2", "name": "B"}], ["9"]))
        self.assertTrue(hub.record_match("ok", "chess", 1,
            [{"id": "1", "name": "A"}, {"id": "1", "name": "A2"}, {"id": "2", "name": "B"}], ["1"]))
        self.assertIn("مسابقه: 1", hub.profile_text("1"))

    def test_minesweeper_records_appear_in_profile_and_leaderboard(self):
        with hub._db() as con:
            con.execute("INSERT INTO mg_mines_records(user_id,wins,best_seconds) VALUES(?,?,?)",
                        ("miner", 4, 18.5))
        self.assertIn("۴", hub.profile_text("miner").translate(str.maketrans("0123456789","۰۱۲۳۴۵۶۷۸۹")))
        self.assertIn("رتبه‌بندی میدان مین", hub.leaderboard_text(game="mines"))
        self.assertIn("18 ثانیه", hub.leaderboard_text(game="mines"))

    def test_message_commands_are_routed(self):
        class Bot:
            def __init__(self): self.sent=[]
            def send_message(self, chat, text, **kwargs): self.sent.append(text)
        bot=Bot()
        message={"chat":{"id":-1},"from":{"id":7,"first_name":"Tester"},"text":"رتبه بازی"}
        self.assertTrue(hub.handle_message(bot,message))
        self.assertIn("رتبه‌بندی",bot.sent[0])


if __name__ == "__main__":
    unittest.main()
