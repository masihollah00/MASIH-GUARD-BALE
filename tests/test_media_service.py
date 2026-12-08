import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import media_service


class FakeBot:
    def __init__(self):
        self.sent=[]
        self.audio=[]
        self.video=[]
        self.answers=[]
    def send_message(self,chat_id,text,**kwargs):
        self.sent.append((chat_id,text,kwargs))
        return {"message_id":len(self.sent)}
    def send_audio(self,chat_id,audio,caption="",**kwargs):
        self.audio.append((chat_id,audio,caption))
    def send_video(self,chat_id,video,caption="",**kwargs):
        self.video.append((chat_id,video,caption))
    def answer_callback(self,callback_id,text="",**kwargs):
        self.answers.append((callback_id,text,kwargs))
        return True


class MediaQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"media.sqlite3"
        self.patch=patch.object(media_service,"DB_PATH",self.path)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.addCleanup(self.temp.cleanup)
        self.bot=FakeBot()
        self.trial=patch("moderation_service.ensure_group_trial",return_value=True)
        self.trial.start()
        self.addCleanup(self.trial.stop)

    def test_audio_is_queued_and_played_by_callback(self):
        message={"chat":{"id":-3003,"type":"supergroup"},
                 "audio":{"file_id":"audio-file","title":"Test track"}}
        self.assertTrue(media_service.handle_message(self.bot,message))
        callback={"data":"md:play","id":"cb","from":{"id":8},"message":{"chat":{"id":-3003,"type":"supergroup"}}}
        with patch("moderation_service.is_group_admin",return_value=True):
            self.assertTrue(media_service.handle_callback(self.bot,callback))
        self.assertEqual(self.bot.audio[0][1],"audio-file")

    def test_html_in_title_is_escaped_in_queue_notice(self):
        message={"chat":{"id":-3003,"type":"supergroup"},"audio":{"file_id":"unsafe-title","title":"<b>fake</b> & track"}}
        self.assertTrue(media_service.handle_message(self.bot,message))
        self.assertIn("&lt;b&gt;fake&lt;/b&gt; &amp; track",self.bot.sent[-1][1])
        self.assertNotIn("<b>fake</b>",self.bot.sent[-1][1])

    def test_duplicate_audio_is_not_added_twice(self):
        message={"chat":{"id":-3003,"type":"supergroup"},"audio":{"file_id":"same-file","title":"Track"}}
        media_service.handle_message(self.bot,message)
        media_service.handle_message(self.bot,message)
        with media_service._db() as db:
            count=db.execute("SELECT COUNT(*) FROM mg_media_queue WHERE chat_id=? AND status='queued'",("-3003",)).fetchone()[0]
        self.assertEqual(count,1)
        self.assertIn("از قبل",self.bot.sent[-1][1])

    def test_queue_is_capped_at_100_pending_items(self):
        with media_service._db() as db:
            db.executemany("INSERT INTO mg_media_queue(chat_id,file_id,media_type,title,status,created) VALUES(?,?,?,?,?,?)",[("-3003",f"file-{i}","audio",f"Track {i}","queued",float(i)) for i in range(100)])
        message={"chat":{"id":-3003,"type":"supergroup"},"audio":{"file_id":"overflow","title":"Overflow"}}
        media_service.handle_message(self.bot,message)
        with media_service._db() as db:
            count=db.execute("SELECT COUNT(*) FROM mg_media_queue WHERE chat_id=? AND status='queued'",("-3003",)).fetchone()[0]
        self.assertEqual(count,100)
        self.assertIn("ظرفیت صف",self.bot.sent[-1][1])

    def test_video_is_ignored_without_group_message(self):
        message={"chat":{"id":-3003,"type":"supergroup"},
                 "video":{"file_id":"video-file","file_name":"clip.mp4"}}
        self.assertFalse(media_service.handle_message(self.bot,message))
        self.assertEqual(self.bot.sent,[])
        self.assertEqual(self.bot.video,[])

    def test_animation_gif_is_ignored_silently(self):
        message={"chat":{"id":-3003,"type":"supergroup"},
                 "animation":{"file_id":"gif-file","mime_type":"video/mp4"}}
        self.assertFalse(media_service.handle_message(self.bot,message))
        self.assertEqual(self.bot.sent,[])

    def test_non_admin_cannot_control_media_queue(self):
        callback={"data":"md:play","id":"cb-denied","from":{"id":9},
                  "message":{"chat":{"id":-3003,"type":"supergroup"}}}
        with patch("moderation_service.is_group_admin",return_value=False):
            self.assertTrue(media_service.handle_callback(self.bot,callback))
        self.assertEqual(self.bot.audio,[])
        self.assertTrue(self.bot.answers[-1][2].get("show_alert"))

    def test_callback_with_unknown_actor_is_denied(self):
        callback={"data":"md:stop","id":"cb-unknown",
                  "message":{"chat":{"id":-3003,"type":"supergroup"}}}
        with patch("moderation_service.is_group_admin") as check:
            self.assertTrue(media_service.handle_callback(self.bot,callback))
        check.assert_not_called()
        self.assertEqual(self.bot.audio,[])



    def test_voice_message_is_ignored_and_never_queued_or_played(self):
        message={"chat":{"id":-3003,"type":"supergroup"},
                 "voice":{"file_id":"voice-file","duration":8}}
        self.assertFalse(media_service.handle_message(self.bot,message))
        with media_service._db() as db:
            count=db.execute("SELECT COUNT(*) FROM mg_media_queue WHERE chat_id=?",("-3003",)).fetchone()[0]
        self.assertEqual(count,0)


    def test_queue_buttons_do_not_claim_voice_chat_or_real_player_playback(self):
        keyboard = media_service._keyboard()["inline_keyboard"]
        labels = [button["text"] for row in keyboard for button in row]
        self.assertIn("📤 ارسال فایل بعدی", labels)
        self.assertNotIn("▶️ پخش / ادامه", labels)


if __name__=="__main__":
    unittest.main()
