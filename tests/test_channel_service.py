import unittest

from channel_service import owner_channel_command


class FakeBot:
    def __init__(self):
        self.sent = []
        self.deleted = []
        self.pinned = []
        self.unpinned = []

    def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))
        return {"message_id": 321}

    def get_chat(self, chat_id):
        return {
            "id": -1001,
            "title": "کانال آزمایشی",
            "username": "sample_channel",
            "type": "channel",
        }

    def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))

    def pin_chat_message(self, chat_id, message_id, **kwargs):
        self.pinned.append((chat_id, message_id, kwargs))

    def unpin_chat_message(self, chat_id, message_id=None):
        self.unpinned.append((chat_id, message_id))


class ChannelCommandTests(unittest.TestCase):
    def setUp(self):
        self.bot = FakeBot()

    def test_channel_post_uses_channel_argument_as_destination(self):
        handled = owner_channel_command(
            self.bot, 55, "/channel_post @sample_channel | سلام به کانال"
        )
        self.assertTrue(handled)
        self.assertEqual(self.bot.sent[0][0], "@sample_channel")
        self.assertEqual(self.bot.sent[0][1], "سلام به کانال")
        self.assertEqual(self.bot.sent[1][0], 55)
        self.assertIn("321", self.bot.sent[1][1])

    def test_channel_post_rejects_missing_body_without_sending_to_channel(self):
        handled = owner_channel_command(
            self.bot, 55, "/channel_post @sample_channel |"
        )
        self.assertTrue(handled)
        self.assertEqual(len(self.bot.sent), 1)
        self.assertEqual(self.bot.sent[0][0], 55)
        self.assertIn("فرمت", self.bot.sent[0][1])

    def test_channel_post_accepts_body_without_pipe(self):
        handled = owner_channel_command(
            self.bot, 55, "/channel_post @sample_channel سلام"
        )
        self.assertTrue(handled)
        self.assertEqual(self.bot.sent[0][0], "@sample_channel")
        self.assertEqual(self.bot.sent[0][1], "سلام")

    def test_channel_info_escapes_untrusted_html(self):
        self.bot.get_chat = lambda _target: {
            "id": -1001, "title": "<script>", "username": "sample",
            "type": "channel",
        }
        self.assertTrue(owner_channel_command(self.bot, 55, "/channel_info @sample"))
        self.assertIn("&lt;script&gt;", self.bot.sent[0][1])
        self.assertEqual(self.bot.sent[0][2]["parse_mode"], "HTML")

    def test_channel_delete_pin_and_unpin_validate_message_ids(self):
        self.assertTrue(owner_channel_command(self.bot, 55, "/channel_delete @sample 12"))
        self.assertTrue(owner_channel_command(self.bot, 55, "/channel_pin @sample 13"))
        self.assertTrue(owner_channel_command(self.bot, 55, "/channel_unpin @sample 14"))
        self.assertEqual(self.bot.deleted, [("@sample", 12)])
        self.assertEqual(self.bot.pinned[0][0:2], ("@sample", 13))
        self.assertEqual(self.bot.unpinned, [("@sample", 14)])


if __name__ == "__main__":
    unittest.main()
