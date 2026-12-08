import unittest

from moderation_rules import DEFAULTS, RULES, detect_violation, enabled_flags
from group_controls import _parse_filter_command, _parse_flood_command, _normalize_domain


class ModerationRuleTests(unittest.TestCase):
    def message(self, text="", **extra):
        return {"text": text, **extra}

    def test_more_than_twenty_independent_filters_exist(self):
        self.assertGreaterEqual(len(RULES), 25)
        self.assertEqual(set(DEFAULTS), set(RULES))

    def test_links_ads_profanity_and_adult_content(self):
        flags = enabled_flags({})
        self.assertEqual(detect_violation(self.message("برو https://example.com"), flags), "link")
        self.assertEqual(detect_violation(self.message("تبلیغ فروش ویژه"), flags), "profanity" if "توهین" in "تبلیغ فروش ویژه" else "ads")
        self.assertEqual(detect_violation(self.message("این محتوای پورن است"), flags), "adult")
        self.assertEqual(detect_violation(self.message("تو احمقی"), flags), "profanity")


    def test_trusted_domains_allow_exact_and_subdomains_only(self):
        flags = enabled_flags({})
        allowed = ["example.com"]
        self.assertIsNone(detect_violation(self.message("https://example.com/page"), flags, allowed))
        self.assertIsNone(detect_violation(self.message("https://news.example.com/page"), flags, allowed))
        self.assertEqual(detect_violation(self.message("https://notexample.com/page"), flags, allowed), "link")
        self.assertEqual(detect_violation(self.message("https://example.com https://evil.test"), flags, allowed), "link")

    def test_hidden_link_entities_respect_trusted_domains(self):
        flags = enabled_flags({})
        message = {"text": "وب‌سایت ما", "entities": [{"type": "text_link", "url": "https://example.com/path"}]}
        self.assertIsNone(detect_violation(message, flags, ["example.com"]))
        message["entities"][0]["url"] = "https://evil.test/path"
        self.assertEqual(detect_violation(message, flags, ["example.com"]), "link")

    def test_invite_and_shortlink_filters_still_block_trusted_domain_exceptions(self):
        flags = enabled_flags({})
        self.assertEqual(detect_violation(self.message("https://t.me/+AbCdEf12345"), flags, ["t.me"]), "invite")
        self.assertEqual(detect_violation(self.message("https://bit.ly/abc"), flags, ["bit.ly"]), "shortlink")

    def test_domain_normalization_accepts_safe_hostnames_only(self):
        self.assertEqual(_normalize_domain("https://www.Example.com/path"), "example.com")
        self.assertIsNone(_normalize_domain("not a domain"))
        self.assertIsNone(_normalize_domain("-bad.example"))

    def test_profanity_filter_catches_punctuation_spacing_and_zero_width_evasion(self):
        flags = enabled_flags({})
        samples = (
            "این حرف کونی بود",
            "این حرف ک.ونی بود",
            "این حرف ک و ن ی بود",
            "این حرف ک_و_ن_ی بود",
            "این حرف ک" + chr(0x200b) + "ونی بود",
            "این حرف کــــونی بود",
            "تو بی‌شعوری",
            "تو ب ی ش ع و ر هستی",
        )
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertEqual(detect_violation(self.message(sample), flags), "profanity")

    def test_profanity_filter_does_not_match_common_clean_words(self):
        flags = enabled_flags({})
        for sample in ("کسی امروز آمد", "کتاب خوب است", "سلام به همه دوستان", "کسالت دارم"):
            with self.subTest(sample=sample):
                self.assertNotEqual(detect_violation(self.message(sample), flags), "profanity")

    def test_profanity_filter_cannot_be_disabled_by_group_setting(self):
        flags = enabled_flags({"moderation_filters": {"profanity": False}})
        self.assertTrue(flags["profanity"])
        self.assertEqual(detect_violation(self.message("ک.ونی"), flags), "profanity")

    def test_shortlinks_scams_and_bulk_mentions(self):
        flags = enabled_flags({"moderation_filters": {"link": False}})
        self.assertEqual(detect_violation(self.message("https://bit.ly/abc"), flags), "shortlink")
        self.assertEqual(detect_violation(self.message("سود تضمینی و برداشت فوری"), flags), "scam")
        self.assertEqual(detect_violation(self.message("@user1 @user2 @user3 @user4 @user5"), flags), "mention_spam")

    def test_each_filter_can_be_disabled(self):
        flags = enabled_flags({"moderation_filters": {"adult": False}})
        self.assertFalse(flags["adult"])
        self.assertEqual(detect_violation(self.message("محتوای پورن"), flags), None)

    def test_anti_flood_command_parser_and_bounds(self):
        self.assertEqual(_parse_flood_command("وضعیت ضدفلود"), ("status", None, None))
        self.assertEqual(_parse_flood_command("تنظیم ضدفلود ۵ ۱۰"), ("set", 5, 10))
        self.assertEqual(_parse_flood_command("تنظیم ضدفلود 12 پیام 20 ثانیه"), ("set", 12, 20))
        self.assertEqual(_parse_flood_command("بازنشانی ضدفلود"), ("set", 8, 6))
        self.assertEqual(_parse_flood_command("تنظیم ضدفلود ۲ ۴"), ("invalid", 2, 4))
        self.assertIsNone(_parse_flood_command("متن عادی گروه"))

    def test_persian_admin_commands_parse(self):
        self.assertEqual(_parse_filter_command("قفل لینک"), ("on", "link"))
        self.assertEqual(_parse_filter_command("قفل لینگ"), ("on", "link"))
        self.assertEqual(_parse_filter_command("قفل فحش"), ("on", "profanity"))
        self.assertEqual(_parse_filter_command("قفل پورن"), ("on", "adult"))
        self.assertEqual(_parse_filter_command("بازکردن تبلیغات"), ("off", "ads"))
        self.assertEqual(_parse_filter_command("وضعیت فیلترها"), ("status", None))



    def test_custom_ad_terms_and_combined_commercial_call_to_action(self):
        flags = enabled_flags({})
        self.assertEqual(detect_violation(self.message("فروشگاه آلفا"), flags, custom_ad_terms=["فروشگاه آلفا"]), "ads")
        self.assertEqual(detect_violation(self.message("تخفیف ویژه، همین حالا خرید کن"), flags), "ads")
        self.assertIsNone(detect_violation(self.message("قیمت کتاب درسی چقدر است؟"), flags))
        self.assertIsNone(detect_violation(self.message("برای خرید کتاب راهنمایی می‌خواهم"), flags))



    def test_custom_mention_and_hashtag_spam_thresholds(self):
        message = {"text": "@aaa @bbb @ccc"}
        self.assertEqual(detect_violation(message, {"mention_spam": True}, spam_limits={"mention_spam": 3}), "mention_spam")
        self.assertIsNone(detect_violation(message, {"mention_spam": True}, spam_limits={"mention_spam": 4}))
        tags = {"text": "#aa #bb #cc #dd #ee"}
        self.assertEqual(detect_violation(tags, {"hashtag_spam": True}, spam_limits={"hashtag_spam": 5}), "hashtag_spam")
        self.assertIsNone(detect_violation(tags, {"hashtag_spam": True}, spam_limits={"hashtag_spam": 6}))

    def test_spam_thresholds_are_clamped_and_invalid_values_fall_back(self):
        message = {"text": "@aaa @bbb @ccc"}
        self.assertEqual(detect_violation(message, {"mention_spam": True}, spam_limits={"mention_spam": 1}), "mention_spam")
        self.assertIsNone(detect_violation(message, {"mention_spam": True}, spam_limits={"mention_spam": "invalid"}))



    def test_custom_emoji_and_caps_spam_thresholds(self):
        emojis = {"text": "😀 😃 😄 😁"}
        self.assertEqual(detect_violation(emojis, {"emoji_spam": True}, spam_limits={"emoji_spam": 4}), "emoji_spam")
        self.assertIsNone(detect_violation(emojis, {"emoji_spam": True}, spam_limits={"emoji_spam": 6}))
        caps = {"text": "ABCDEFGHIJKL"}
        self.assertEqual(detect_violation(caps, {"caps_spam": True}, spam_limits={"caps_spam": 10}), "caps_spam")
        self.assertIsNone(detect_violation(caps, {"caps_spam": True}, spam_limits={"caps_spam": 13}))



    def test_custom_phone_and_email_spam_thresholds(self):
        phones = {"text": "+1 202 555 0123 and +1 202 555 0199"}
        self.assertEqual(detect_violation(phones, {"phone_spam": True}, spam_limits={"phone_spam": 2}), "phone_spam")
        self.assertIsNone(detect_violation(phones, {"phone_spam": True}, spam_limits={"phone_spam": 3}))
        emails = {"text": "a@example.com b@example.org c@example.net"}
        self.assertEqual(detect_violation(emails, {"email_spam": True}, spam_limits={"email_spam": 3}), "email_spam")
        self.assertIsNone(detect_violation(emails, {"email_spam": True}, spam_limits={"email_spam": 4}))


if __name__ == "__main__":
    unittest.main()
