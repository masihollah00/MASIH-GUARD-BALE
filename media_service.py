"""Group media queue for user-supplied Bale audio/video files.

Bale delivers media as messages; the Bot API cannot pause/seek or retract media
already delivered. Controls therefore manage a queue and send the selected item.
"""
import sqlite3
import html
import time
from config import DB_PATH

def _db():
    db=sqlite3.connect(str(DB_PATH),timeout=30)
    db.row_factory=sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS mg_media_queue(
        id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
        file_id TEXT NOT NULL, media_type TEXT NOT NULL, title TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'queued', created REAL NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_media_chat ON mg_media_queue(chat_id,status,id)")
    return db

def _keyboard():
    return {"inline_keyboard":[
        [{"text":"▶️ پخش / ادامه","callback_data":"md:play"},{"text":"⏭ بعدی","callback_data":"md:next"}],
        [{"text":"📃 فهرست انتظار","callback_data":"md:list"},{"text":"⏹ توقف صف","callback_data":"md:stop"}]
    ]}

def _say(bot,chat,text):
    return bot.send_message(chat,text,reply_markup=_keyboard())

def handle_message(bot,message):
    chat=message.get("chat") or {}
    if chat.get("type") not in ("group","supergroup"):return False
    chat_id=chat.get("id")
    from moderation_service import ensure_group_trial
    if not ensure_group_trial(bot,message):return True
    # Audio-only queue: ignore video, GIF/animation and video-note updates silently.
    media=None;kind=None;title=None
    for key in ("audio","voice"):
        if isinstance(message.get(key),dict):
            media=message[key];kind="audio"
            title=media.get("title") or media.get("file_name") or ("پیام صوتی" if key=="voice" else "فایل صوتی")
            break
    if media is None:
        doc=message.get("document") or {}
        mime=str(doc.get("mime_type") or "").casefold()
        if mime.startswith("audio/"):
            media=doc;kind="audio";title=doc.get("file_name") or "فایل صوتی"
    if not media:return False
    file_id=media.get("file_id")
    if not file_id:return False
    safe_title = str(title or kind or "فایل صوتی").strip()[:180]
    with _db() as db:
        count=db.execute("SELECT COUNT(*) FROM mg_media_queue WHERE chat_id=? AND status='queued'",(str(chat_id),)).fetchone()[0]
        if count >= 100:
            _say(bot,chat_id,"⚠️ ظرفیت صف صوتی این گروه تکمیل شده است؛ ابتدا چند مورد را پخش یا متوقف کنید.")
            return True
        duplicate=db.execute("SELECT 1 FROM mg_media_queue WHERE chat_id=? AND file_id=? AND status='queued' LIMIT 1",(str(chat_id),str(file_id))).fetchone()
        if duplicate:
            _say(bot,chat_id,"ℹ️ این فایل از قبل در صف انتظار همین گروه قرار دارد.")
            return True
        db.execute("INSERT INTO mg_media_queue(chat_id,file_id,media_type,title,status,created) VALUES(?,?,?,?,?,?)",
                   (str(chat_id),str(file_id),kind,safe_title,"queued",time.time()))
        count += 1
    _say(bot,chat_id,f"🎵 <b>فایل صوتی به صف افزوده شد</b>\n{html.escape(safe_title)}\nموارد در انتظار پخش: {count}\nبرای مدیریت فهرست، از دکمه‌های زیر استفاده کنید.")
    return True

def _next(bot,chat_id):
    with _db() as db:
        row=db.execute("SELECT * FROM mg_media_queue WHERE chat_id=? AND status='queued' ORDER BY id LIMIT 1",(str(chat_id),)).fetchone()
        if not row:
            _say(bot,chat_id,"فهرست پخش خالی است. یک فایل صوتی یا ویس در گروه ارسال کنید.")
            return True
        db.execute("UPDATE mg_media_queue SET status='sent' WHERE id=?",(row["id"],))
    try:
        if row["media_type"]=="audio":
            bot.send_audio(chat_id,row["file_id"],caption=f"🎵 {row['title']}")
        else:
            bot.send_video(chat_id,row["file_id"],caption=f"🎬 {row['title']}")
        _say(bot,chat_id,f"▶️ ارسال شد: <b>{html.escape(str(row['title'] or 'فایل صوتی'))}</b>\nبرای پخش مورد بعدی، دکمه «بعدی» را انتخاب کنید.")
    except Exception:
        with _db() as db:db.execute("UPDATE mg_media_queue SET status='failed' WHERE id=?",(row["id"],))
        _say(bot,chat_id,"⚠️ بله نتوانست این فایل را ارسال کند؛ ممکن است شناسه فایل نامعتبر باشد یا ربات مجوز لازم را نداشته باشد.")
    return True

def handle_callback(bot,callback):
    data=str(callback.get("data") or "")
    if not data.startswith("md:"):return False
    msg=callback.get("message") or {};chat=msg.get("chat") or {};chat_id=chat.get("id")
    action=data.split(":",1)[1]
    if chat.get("type") not in ("group","supergroup"):
        try: bot.answer_callback(callback.get("id"),"مدیریت صف فقط در گروه امکان‌پذیر است.",show_alert=True)
        except Exception: pass
        return True
    actor=callback.get("from") or callback.get("from_user") or callback.get("user") or {}
    uid=actor.get("id")
    from moderation_service import is_group_admin
    if uid is None or is_group_admin(bot,chat_id,uid) is not True:
        try: bot.answer_callback(callback.get("id"),"کنترل صف رسانه فقط برای مدیران گروه مجاز است.",show_alert=True)
        except Exception: pass
        return True
    try: bot.answer_callback(callback.get("id"),"در حال اجرا…")
    except Exception: pass
    if action in ("play","next"):return _next(bot,chat_id)
    if action=="stop":
        with _db() as db:
            db.execute("UPDATE mg_media_queue SET status='stopped' WHERE chat_id=? AND status='queued'",(str(chat_id),))
        _say(bot,chat_id,"⏹ فهرست انتظار متوقف شد. فایل‌هایی که پیش‌تر ارسال شده‌اند، از راه دور قابل توقف نیستند.")
        return True
    if action=="list":
        with _db() as db:
            rows=db.execute("SELECT title,media_type,status FROM mg_media_queue WHERE chat_id=? ORDER BY id DESC LIMIT 10",(str(chat_id),)).fetchall()
        if not rows:_say(bot,chat_id,"فهرست انتظار رسانه خالی است.")
        else:
            lines=["📃 <b>آخرین موارد فهرست انتظار</b>"]
            for row in reversed(rows):
                lines.append(f"• {'🎵' if row['media_type']=='audio' else '🎬'} {html.escape(str(row['title'] or 'فایل صوتی'))} — {html.escape(str(row['status'] or 'نامشخص'))}")
            _say(bot,chat_id,"\n".join(lines))
        return True
    return True
