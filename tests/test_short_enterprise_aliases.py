import unittest

from command_aliases import translate_persian_command


class ShortEnterpriseAliasTests(unittest.TestCase):
    def test_short_group_commands(self):
        cases = {
            "داشبورد": "/enterprise_dashboard",
            "رشد گروه": "/enterprise_growth",
            "سوال وضعیت": "/faq وضعیت",
            "ثبت سوال قوانین | پاسخ": "/faq_add قوانین | پاسخ",
            "قانون جدید سلام | خوش آمدی": "/rule_add سلام | خوش آمدی",
            "قانون پاک کن": "/rules_clear",
            "یادآوری ۲۰۲۷-۰۱-۰۱ ۱۰:۳۰ | جلسه": "/schedule 2027-01-01 10:30 | جلسه",
            "پیام‌های زمان‌دار": "/schedules",
            "پرونده جدید مورد مهم": "/case_add مورد مهم",
            "پرونده‌ها": "/cases",
            "اسم گروه گروه آزمایشی": "/group_brand گروه آزمایشی",
            "قابلیت روشن faq": "/feature_on faq",
            "قابلیت خاموش faq": "/feature_off faq",
            "نسخه‌ها": "/settings_history",
            "بازیابی نسخه ۱۲": "/settings_restore 12",
            "اعلان‌ها": "/group_notifications",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(translate_persian_command(source), expected)

    def test_owner_shortcuts(self):
        self.assertEqual(translate_persian_command("سازمان"), "/enterprise")
        self.assertEqual(translate_persian_command("مشتری‌ها"), "/customers")
        self.assertEqual(translate_persian_command("نماینده‌ها"), "/resellers")
        self.assertEqual(translate_persian_command("درخواست‌های تمدید"), "/reseller_requests")

    def test_legacy_long_commands_still_work(self):
        self.assertEqual(translate_persian_command("داشبورد سازمانی گروه"), "/enterprise_dashboard")
        self.assertEqual(translate_persian_command("ثبت پرسش قوانین | پاسخ"), "/faq_add قوانین | پاسخ")
        self.assertEqual(translate_persian_command("درخواست تمدید گروه -100123 30"), "/reseller_request گروه -100123 30")


if __name__ == "__main__":
    unittest.main()
