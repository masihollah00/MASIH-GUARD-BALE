import unittest

from advanced_suite_service import _norm


class AdvancedSuiteNormalizationTests(unittest.TestCase):
    def test_persian_and_arabic_digits_are_normalized(self):
        self.assertEqual(_norm("تیکت پاسخ ۱۲۳ | متن"), "تیکت پاسخ 123 | متن")
        self.assertEqual(_norm("مأموریت ٥٠٠"), "مأموریت 500")

    def test_zero_width_non_joiner_is_preserved_for_command_matching(self):
        self.assertEqual(_norm("تیکت‌ها"), "تیکت‌ها")
        self.assertEqual(_norm("نقش‌ها"), "نقش‌ها")


if __name__ == "__main__":
    unittest.main()
