from pathlib import Path
import re
import unittest


class MiniAppStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (Path(__file__).resolve().parents[1] / "miniapp" / "index.html").read_text(encoding="utf-8")

    def test_original_miniapp_sections_and_navigation_exist(self):
        for page in ("homePage", "commandsPage", "guidePage", "gamesPage", "adsPage", "profilePage"):
            self.assertIn(f'id="{page}"', self.html)
        self.assertEqual(len(re.findall(r'data-page="', self.html)), 6)

    def test_searchable_command_library_and_all_26_filters_exist(self):
        self.assertIn('id="commandSearch"', self.html)
        self.assertIn('id="commandList"', self.html)
        match = re.search(r'const filterRules=\[(.*?)\];', self.html, re.S)
        self.assertIsNotNone(match)
        self.assertEqual(len(re.findall(r'"[^"]+"', match.group(1))), 26)
        for command in ("/gpanel", "/gstats", "/setjoin", "/setadd", "/channel_post", "/grant_group"):
            self.assertIn(command, self.html)

    def test_all_15_game_cards_are_present(self):
        match = re.search(r'const games=\[(.*?)\];\s*const features=', self.html, re.S)
        self.assertIsNotNone(match)
        self.assertEqual(len(re.findall(r'\{id:"', match.group(1))), 15)

    def test_reference_branding_is_not_present(self):
        for foreign_brand in ("GoRoohHBaN", "AEGIS", "GoRoohBanBot"):
            self.assertNotIn(foreign_brand.casefold(), self.html.casefold())


if __name__ == "__main__":
    unittest.main()
