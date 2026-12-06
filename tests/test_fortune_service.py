import unittest

from fortune_service import _shape, _font


class PersianFortuneTypographyTests(unittest.TestCase):
    def test_persian_text_is_shaped_before_drawing(self):
        source = "فال امروز شما"
        rendered = _shape(source)
        self.assertNotEqual(rendered, source)
        self.assertTrue(rendered)

    def test_font_loader_returns_a_real_truetype_font(self):
        font = _font(32, bold=False)
        self.assertIsNotNone(font)
        self.assertTrue(hasattr(font, "getbbox"))

    def test_fortune_card_is_a_valid_png_and_uses_persian_numbering(self):
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        from fortune_service import FORTUNES, create_fortune_card

        # Use a deterministic fortune while allowing star-radius choices
        # to keep returning integers during card rendering.
        with patch(
            "fortune_service.random.choice",
            side_effect=lambda values: (
                ("سپیده‌ی تازه · 12", "امروز با آرامش و برنامه‌ریزی پیش برو.")
                if values is FORTUNES else values[0]
            ),
        ):
            path, title, fortune = create_fortune_card()
        try:
            self.assertEqual(title, "سپیده‌ی تازه · ۱۲")
            self.assertEqual(fortune, "امروز با آرامش و برنامه‌ریزی پیش برو.")
            with Image.open(path) as image:
                self.assertEqual(image.format, "PNG")
                self.assertEqual(image.size, (1080, 1350))
        finally:
            Path(path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
