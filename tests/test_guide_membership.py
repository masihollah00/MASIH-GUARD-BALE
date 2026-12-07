import sqlite3
import tempfile
import unittest
from pathlib import Path
from guide_membership import check_guide_membership, handle_join_callback, require_guide_membership


class FakeBot:
    def __init__(self, member=None, error=None):
        self.member = member
        self.error = error
        self.sent = []
        self.edits = []
        self.answers = []
    def get_chat_member(self, chat_id, user_id):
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
    def test_accepts_confirmed_member_roles(self):
        for status in ("member", "administrator", "creator", "owner"):
            bot = FakeBot({"status": status})
            self.assertEqual(check_guide_membership(bot, 123), (True, "joined"))

    def test_accepts_bale_role_and_wrapped_member_response_shapes(self):
        variants = (
            {"role": "administrator"},
            {"role": "admin"},
            {"member_status": "creator"},
            {"result": {"status": "administrator"}},
            {"data": {"role": "owner"}},
            {"chat_member": {"status": "member"}},
        )
        for member in variants:
            with self.subTest(member=member):
                self.assertEqual(check_guide_membership(FakeBot(member), 123), (True, "joined"))

    def test_unknown_role_does_not_get_membership_access(self):
        for member in ({"role": "left"}, {"member_status": "kicked"}, {"status": "pending"}):
            with self.subTest(member=member):
                self.assertEqual(check_guide_membership(FakeBot(member), 123), (False, "not_joined"))

    def test_restricted_user_only_passes_when_is_member_true(self):
        self.assertEqual(check_guide_membership(FakeBot({"status": "restricted", "is_member": True}), 123), (True, "joined"))
        self.assertEqual(check_guide_membership(FakeBot({"status": "restricted", "is_member": False}), 123), (False, "not_joined"))

    def test_left_kicked_unknown_and_missing_member_fail_closed(self):
        for member in ({"status": "left"}, {"status": "kicked"}, {"status": "banned"}, {"status": "unknown"}, None, {}):
            self.assertFalse(check_guide_membership(FakeBot(member), 123)[0])

    def test_api_error_fails_closed_and_prompts_retry(self):
        bot = FakeBot(error=RuntimeError("channel lookup failed"))
        self.assertFalse(require_guide_membership(bot, -100, 123))
        self.assertTrue(any("دسترسی محدود" in item[1] for item in bot.sent))
        self.assertTrue(any("ربات باید مدیر کانال راهنما باشد" in item[1] for item in bot.sent))

    def test_successful_check_sends_congratulations_and_reprompts_command(self):
        bot = FakeBot({"status": "member"})
        callback = {
            "id": "cb-1", "data": "mgjoin:check", "from": {"id": 123},
            "message": {"message_id": 50, "chat": {"id": -100, "type": "supergroup"}},
        }
        self.assertTrue(handle_join_callback(bot, callback, lambda *_: True))
        self.assertIn("فعال شد", bot.edits[-1][2])
        self.assertIn("دوباره", bot.edits[-1][2])

    def test_non_admin_cannot_use_join_confirmation_in_group(self):
        bot = FakeBot({"status": "member"})
        callback = {
            "id": "cb-2", "data": "mgjoin:check", "from": {"id": 123},
            "message": {"message_id": 50, "chat": {"id": -100, "type": "supergroup"}},
        }
        self.assertTrue(handle_join_callback(bot, callback, lambda *_: False))
        self.assertEqual(bot.edits, [])
        self.assertTrue(bot.answers[-1][2].get("show_alert"))

    def test_panel_action_opens_panel_only_after_membership_confirmed(self):
        bot = FakeBot({"status": "member"})
        opened = []
        callback = {
            "id": "cb-3", "data": "mgjoin:panel", "from": {"id": 123},
            "message": {"message_id": 50, "chat": {"id": -100, "type": "supergroup"}},
        }
        def open_panel(*args, **kwargs):
            opened.append((args, kwargs))
        self.assertTrue(handle_join_callback(bot, callback, lambda *_: True, open_panel=open_panel))
        self.assertEqual(len(opened), 1)

    def test_panel_action_self_attestation_opens_panel_for_group_admin(self):
        bot = FakeBot({"status": "left"})
        opened = []
        callback = {
            "id": "cb-4", "data": "mgjoin:panel", "from": {"id": 123},
            "message": {"message_id": 50, "chat": {"id": -100, "type": "supergroup"}},
        }
        from unittest.mock import patch
        with patch("guide_membership._approve") as approve:
            self.assertTrue(handle_join_callback(bot, callback, lambda *_: True, open_panel=lambda *a, **k: opened.append(True)))
        approve.assert_called_once_with(123)
        self.assertEqual(opened, [True])

    def test_join_confirmation_does_not_call_channel_membership_api(self):
        bot = FakeBot(error=RuntimeError("channel API unavailable"))
        callback = {
            "id": "cb-5", "data": "mgjoin:check", "from": {"id": 456},
            "message": {"message_id": 51, "chat": {"id": -100, "type": "supergroup"}},
        }
        from unittest.mock import patch
        with patch("guide_membership._approve") as approve:
            self.assertTrue(handle_join_callback(bot, callback, lambda *_: True))
        approve.assert_called_once_with(456)
        self.assertIn("فعال شد", bot.edits[-1][2])

    def test_self_attestation_persists_and_skips_future_channel_api_checks(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = Path(folder) / "guide.sqlite3"
            def connect():
                return sqlite3.connect(str(db_path))
            bot = FakeBot(error=RuntimeError("channel API should not be called"))
            from guide_membership import _approve
            from unittest.mock import patch
            with patch("guide_membership.connect", side_effect=connect):
                _approve(789)
                self.assertTrue(require_guide_membership(bot, -100, 789))
            self.assertEqual(bot.sent, [])

    def test_unapproved_user_still_requires_membership_check(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = Path(folder) / "guide.sqlite3"
            def connect():
                return sqlite3.connect(str(db_path))
            bot = FakeBot({"status": "left"})
            from unittest.mock import patch
            with patch("guide_membership.connect", side_effect=connect):
                self.assertFalse(require_guide_membership(bot, -100, 790))
            self.assertTrue(bot.sent)


if __name__ == "__main__":
    unittest.main()
