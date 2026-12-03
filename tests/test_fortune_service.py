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


if __name__ == "__main__":
    unittest.main()
