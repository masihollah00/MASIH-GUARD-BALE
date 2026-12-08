import unittest
import guide_membership
from guide_membership import check_guide_membership, handle_join_callback, require_guide_membership

# Membership verification tests exercise the opt-in feature explicitly.
guide_membership.GUIDE_MEMBERSHIP_ENABLED = True


class FakeBot:
    def __init__(self, member=None, error=None):
        self.member = member
        self.error = error
        self.sent = []
        self.edits = []
        self.answers = []
        self.member_calls = 0

    def get_chat_member(self, chat_id, user_id):
        self.member_calls += 1
        if self.error:
            raise self.error
        return self.member

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 91}

    def edit_message_text(self, chat_id, message_id, text, **kwargs):
        self.edits.append((chat_id, message_id, text, kwargs))
        return True

    def answer_callback(self, callback_id, text="", **kwargs):
        self.answers.append((callback_id, text, kwargs))
        return True


class GuideMembershipTests(unittest.TestCase):
    def test_gate_is_disabled_by_default_switch(self):
        previous = guide_membership.GUIDE_MEMBERSHIP_ENABLED
        try:
            guide_membership.GUIDE_MEMBERSHIP_ENABLED = False
            bot = FakeBot(error=RuntimeError("must not be called"))
            self.assertTrue(require_guide_membership(bot, -100, 123))
            self.assertEqual(bot.member_calls, 0)
            self.assertTrue(handle_join_callback(bot, self.callback(), lambda *_: True))
            self.assertEqual(bot.member_calls, 0)
            self.assertFalse(bot.sent)
        finally:
            guide_membership.GUIDE_MEMBERSHIP_ENABLED = previous

    def callback(self, action="check"):
        return {
            "id": "cb-1", "data": "mgjoin:" + action, "from": {"id": 123},
            "message": {"message_id": 50, "chat": {"id": -100, "type": "supergroup"}},
        }

    def test_accepts_confirmed_member_roles(self):
        for status in ("member", "administrator", "creator", "owner"):
            self.assertEqual(check_guide_membership(FakeBot({"status": status}), 123), (True, "joined"))

    def test_accepts_wrapped_bale_member_shapes(self):
        variants = (
            {"role": "administrator"}, {"role": "admin"}, {"member_status": "creator"},
            {"result": {"status": "administrator"}}, {"data": {"role": "owner"}},
            {"chat_member": {"status": "member"}},
        )
        for member in variants:
            with self.subTest(member=member):
                self.assertEqual(check_guide_membership(FakeBot(member), 123), (True, "joined"))

    def test_unknown_left_kicked_and_restricted_nonmember_fail_closed(self):
        variants = (
            {"role": "left"}, {"member_status": "kicked"}, {"status": "pending"},
            {"status": "restricted", "is_member": False}, {"status": "banned"}, None, {},
        )
        for member in variants:
            with self.subTest(member=member):
                self.assertFalse(check_guide_membership(FakeBot(member), 123)[0])

    def test_restricted_member_passes_only_when_is_member_true(self):
        self.assertEqual(check_guide_membership(
            FakeBot({"status": "restricted", "is_member": True}), 123
        ), (True, "joined"))

    def test_api_error_fails_closed_and_prompts_admin_to_check_bot_channel_access(self):
        bot = FakeBot(error=RuntimeError("channel lookup failed"))
        self.assertFalse(require_guide_membership(bot, -100, 123))
        self.assertTrue(any("دسترسی محدود" in item[1] for item in bot.sent))
        self.assertTrue(any("مالک باید دسترسی" in item[1] for item in bot.sent))

    def test_confirmed_join_callback_sends_success(self):
        bot = FakeBot({"status": "member"})
        self.assertTrue(handle_join_callback(bot, self.callback(), lambda *_: True))
        self.assertIn("عضویت شما با موفقیت تأیید شد", bot.edits[-1][2])
        self.assertEqual(bot.member_calls, 1)

    def test_non_admin_cannot_confirm_membership(self):
        bot = FakeBot({"status": "member"})
        self.assertTrue(handle_join_callback(bot, self.callback(), lambda *_: False))
        self.assertEqual(bot.member_calls, 0)
        self.assertEqual(bot.edits, [])
        self.assertTrue(bot.answers[-1][2].get("show_alert"))

    def test_left_member_is_not_activated_by_clicking_button(self):
        bot = FakeBot({"status": "left"})
        self.assertTrue(handle_join_callback(bot, self.callback(), lambda *_: True))
        self.assertIn("عضویت هنوز تأیید نشد", bot.edits[-1][2])
        self.assertNotIn("موفقیت تأیید شد", bot.edits[-1][2])

    def test_api_failure_is_not_activated_by_clicking_button(self):
        bot = FakeBot(error=RuntimeError("channel API unavailable"))
        self.assertTrue(handle_join_callback(bot, self.callback(), lambda *_: True))
        self.assertTrue(bot.answers[-1][2].get("show_alert"))
        self.assertIn("عضویت هنوز تأیید نشد", bot.edits[-1][2])

    def test_panel_opens_only_after_live_membership_confirmation(self):
        bot = FakeBot({"status": "member"})
        opened = []
        self.assertTrue(handle_join_callback(
            bot, self.callback("panel"), lambda *_: True,
            open_panel=lambda *args, **kwargs: opened.append(True),
        ))
        self.assertEqual(opened, [True])

    def test_panel_does_not_open_for_nonmember(self):
        bot = FakeBot({"status": "left"})
        opened = []
        self.assertTrue(handle_join_callback(
            bot, self.callback("panel"), lambda *_: True,
            open_panel=lambda *args, **kwargs: opened.append(True),
        ))
        self.assertEqual(opened, [])


if __name__ == "__main__":
    unittest.main()
