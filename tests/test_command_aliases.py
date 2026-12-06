import unittest

from command_aliases import ALIASES, translate_persian_command


class PersianCommandAliasTests(unittest.TestCase):
    def test_account_and_utility_aliases(self):
        cases = {
            "راهنما": "/help",
            "راهنمای ربات": "/help",
            "آیدی من": "/myid",
            "شناسه کاربری من": "/myid",
            "وضعیت حساب": "/status",
            "پینگ": "/ping",
            "آمار سامانه": "/owner_stats",
            "تقویم": "/calendar",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(translate_persian_command(source), expected)

    def test_owner_renewal_commands_preserve_all_arguments(self):
        cases = {
            "تمدید کاربر 123456 30": "/grant 123456 30",
            "تمدید گروه -100123456 60": "/grant_group -100123456 60",
            "تمدید اعتبار کاربر 123456 90": "/grant 123456 90",
            "تمدید اعتبار گروه -100123456 90": "/grant_group -100123456 90",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(translate_persian_command(source), expected)

    def test_persian_and_arabic_digits_are_normalized(self):
        self.assertEqual(
            translate_persian_command("پاسخ به درخواست پشتیبانی ۱۲۳ متن پاسخ"),
            "/supportreply 123 متن پاسخ",
        )
        self.assertEqual(
            translate_persian_command("تنظیم دعوت ٣"),
            "/setadd 3",
        )

    def test_extra_spaces_and_zwnj_do_not_drop_arguments(self):
        self.assertEqual(
            translate_persian_command("فعال‌سازی ویژه کاربر   ۱۲۳   ۳۰"),
            "/supportvip 123 30",
        )
        self.assertEqual(
            translate_persian_command("هدیه الماس   123 ۵۰"),
            "/gift 123 50",
        )

    def test_help_includes_new_vip_commands(self):
        from command_aliases import persian_help_text
        help_text = persian_help_text()
        for command in (
            "افزودن واژه ممنوع عبارت", "فهرست فیلتر سفارشی",
            "حالت اضطراری روشن", "گزارش هفتگی گروه",
            "گزارش ماهانه گروه", "رتبه‌بندی اعضا",
        ):
            self.assertIn(command, help_text)

    def test_existing_english_slash_commands_remain_compatible(self):
        self.assertEqual(translate_persian_command("/grant 123 30"), "/grant 123 30")
        self.assertEqual(translate_persian_command("/daily ۱۲"), "/daily 12")


    def test_every_registered_alias_has_a_stable_translation(self):
        for phrase, command in ALIASES:
            with self.subTest(phrase=phrase):
                if phrase.endswith(" "):
                    source = phrase + "123 30"
                    expected = command + "123 30"
                else:
                    source = phrase
                    expected = command
                self.assertEqual(translate_persian_command(source), expected)


if __name__ == "__main__":
    unittest.main()
