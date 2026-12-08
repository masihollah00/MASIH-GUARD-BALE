import json
import unittest
from pathlib import Path

from miniapp_service import (
    parse_game_launch, ADVANCED_GAME_COMMANDS, MAFIA_GAME_COMMANDS,
    MINES_GAME_COMMANDS, BOARD_GAME_COMMANDS, BATTLESHIP_GAME_COMMANDS, CHESS_GAME_COMMANDS,
    BANG_GAME_COMMANDS,
)


class MiniAppServiceTests(unittest.TestCase):
    def test_only_advanced_and_safe_games_are_allowlisted(self):
        self.assertEqual(BOARD_GAME_COMMANDS, {"ludo": "لودو", "snakes": "مار و پله"})
        self.assertEqual(BATTLESHIP_GAME_COMMANDS, {"battleship": "نبرد دریایی"})
        self.assertEqual(CHESS_GAME_COMMANDS, {"chess": "شطرنج"})
        self.assertEqual(parse_game_launch(json.dumps({"action": "launch_game", "game": "chess"})),
                         ("chess", "شطرنج", "chess"))
        self.assertEqual(parse_game_launch(json.dumps({"action": "launch_game", "game": "battleship"})),
                         ("battleship", "نبرد دریایی", "battleship"))
        self.assertEqual(len(ADVANCED_GAME_COMMANDS), 4)
        self.assertEqual(MAFIA_GAME_COMMANDS, {"mafia": "/mafia"})
        self.assertEqual(BANG_GAME_COMMANDS, {"bang": "بنگ"})
        self.assertEqual(parse_game_launch(json.dumps({"action": "launch_game", "game": "bang"})),
                         ("bang", "بنگ", "bang"))
        self.assertEqual(MINES_GAME_COMMANDS, {"mines": "میدان مین"})
        for game_id in BOARD_GAME_COMMANDS:
            self.assertEqual(parse_game_launch(json.dumps({"action": "launch_game", "game": game_id})),
                             ("board", BOARD_GAME_COMMANDS[game_id], game_id))
        for game_id in ADVANCED_GAME_COMMANDS:
            engine, command, parsed_id = parse_game_launch(json.dumps({"action": "launch_game", "game": game_id}))
            self.assertEqual((engine, parsed_id), ("advanced", game_id))
            self.assertTrue(command)
        self.assertEqual(parse_game_launch(json.dumps({"action": "launch_game", "game": "mines"})),
                         ("mines", "میدان مین", "mines"))
        self.assertEqual(parse_game_launch(json.dumps({"action": "launch_game", "game": "mafia"})),
                         ("mafia", "/mafia", "mafia"))
        for retired in ("tic", "number", "word", "quiz", "chain", "dice",
                        "arc_blackjack", "arc_poker", "arc_roulette", "arc_baccarat",
                        "arc_craps", "arc_slots", "arc_wheel", "arc_sports"):
            with self.subTest(retired=retired), self.assertRaises(ValueError):
                parse_game_launch(json.dumps({"action": "launch_game", "game": retired}))

    def test_rejects_unknown_action_and_game(self):
        with self.assertRaises(ValueError):
            parse_game_launch('{"action":"admin","game":"tic"}')
        with self.assertRaises(ValueError):
            parse_game_launch('{"action":"launch_game","game":"unknown"}')

    def test_rejects_malformed_and_oversized_payloads(self):
        with self.assertRaises(ValueError):
            parse_game_launch("{broken")
        with self.assertRaises(ValueError):
            parse_game_launch("x" * 4097)

    def test_mini_app_contains_bale_sdk_and_every_game_card(self):
        page = Path(__file__).resolve().parents[1] / "miniapp" / "index.html"
        html = page.read_text(encoding="utf-8")
        self.assertIn("https://tapi.bale.ai/miniapp.js?3", html)
        self.assertIn("sendData", html)
        for game_id in list(BOARD_GAME_COMMANDS) + list(BATTLESHIP_GAME_COMMANDS) + list(CHESS_GAME_COMMANDS) + list(ADVANCED_GAME_COMMANDS) + list(MAFIA_GAME_COMMANDS) + list(MINES_GAME_COMMANDS) + list(BANG_GAME_COMMANDS):
            self.assertIn('id:"' + game_id + '"', html)
        # Mini App navigation and primary actions must be wired to handlers.
        for marker in (
            'onclick="showPage(\'games\')"',
            'onclick="showPage(\'features\')"',
            'onclick="showPage(\'assistant\')"',
            'id="launchButton"',
            'id="copyAllCommands"',
            'id="copyUserId"',
            'function openFeature(i)',
            'const featureActionMap=',
            'function sendAssistantQuestion()',
            'function openSupport()',
            'function closeSheet()',
            'function closeFeature()',
            'document.querySelectorAll("#allGames .game").forEach',
            'document.querySelectorAll("#featuredGames .game").forEach',
            'document.getElementById("launchButton").addEventListener("click"',
            'document.getElementById("favoriteButton").addEventListener("click"',
            'document.getElementById("copyAllCommands").addEventListener("click"',
            'root.querySelectorAll(".command-card").forEach',
        ):
            self.assertIn(marker, html)
        for command in (
            "افزودن واژه ممنوع عبارت", "حذف واژه ممنوع عبارت",
            "افزودن واژه مجاز عبارت", "حذف واژه مجاز عبارت",
            "فهرست فیلتر سفارشی", "حالت اضطراری روشن",
            "حالت اضطراری خاموش", "وضعیت حالت اضطراری",
            "رتبه‌بندی اعضا", "گزارش هفتگی گروه", "گزارش ماهانه گروه",
        ):
            self.assertIn('cmd:"' + command + '"', html)
        self.assertIn('data-command-category="امنیت VIP"', html)
        self.assertIn('data-command-category="تحلیل VIP"', html)
        self.assertIn('data-command-category="الماس و VIP"', html)
        for command in (
            "تنظیم متن استارت متن دلخواه", "پیش‌نمایش استارت",
            "استارت پیش‌فرض", "تنظیم متن راهنما متن دلخواه",
            "پیش‌نمایش راهنما", "راهنما پیش‌فرض",
        ):
            self.assertRegex(html, r'\{cat:"مالک ربات",title:"[^"]+",cmd:"' + command + r'"')
        self.assertNotIn('data-command-category="الماس و اشتراک ویژه"', html)
        self.assertIn("یک مرکز فرماندهی برای گروه‌های بله", html)
        self.assertIn("نمایش یک گزینه در صفحه به‌تنهایی به معنی فعال بودن آن نیست", html)


if __name__ == "__main__":
    unittest.main()
