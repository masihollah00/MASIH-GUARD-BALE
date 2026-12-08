"""Per-member automatic topic labels for Bale groups."""
import html
import logging
import re

from database import connect
from moderation_service import is_group_admin

log = logging.getLogger("masih-guard-topics")
GROUP_TYPES = ("group", "supergroup")
SET_PREFIXES = ("تنظیم سوژه ", "تنظیم برچسب ", "تنظیم لقب ")
REMOVE_COMMANDS = ("حذف سوژه", "پاک کردن سوژه", "لغو سوژه", "حذف برچسب")
STATUS_COMMANDS = ("وضعیت سوژه", "سوژه فعلی", "برچسب فعلی")


def _ensure():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mg_group_topics(
            chat_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            label TEXT NOT NULL,
            created_by TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_id,user_id)
        )""")


def _target_id(message):
    reply = message.get("reply_to_message") or message.get("reply_to") or {}
    sender = reply.get("from") or reply.get("from_user") or {}
    return sender.get("id"), reply.get("message_id") or reply.get("id")


def _reply(bot, chat_id, message_id, text):
    kwargs = {"parse_mode": "HTML"}
    if message_id is not None:
        kwargs["reply_to_message_id"] = message_id
    return bot.send_message(chat_id, text, **kwargs)


def handle_topic_message(bot, message):
    chat = message.get("chat") or {}
    if chat.get("type") not in GROUP_TYPES:
        return False
    chat_id = chat.get("id")
    sender = message.get("from") or message.get("from_user") or {}
    uid = sender.get("id")
    raw = str(message.get("text") or "").strip()
    lowered = raw.casefold().replace("ي", "ی").replace("ك", "ک")

    action = None
    label = None
    for prefix in SET_PREFIXES:
        normalized_prefix = prefix.casefold().replace("ي", "ی").replace("ك", "ک")
        if lowered.startswith(normalized_prefix):
            action = "set"
            label = raw[len(prefix):].strip()
            break
    if action is None and lowered in REMOVE_COMMANDS:
        action = "remove"
    elif action is None and lowered in STATUS_COMMANDS:
        action = "status"

    if action is not None:
        if uid is None or is_group_admin(bot, chat_id, uid) is not True:
            _reply(bot, chat_id, message.get("message_id"),
                   "⛔ تنظیم سوژه فقط برای مدیران تأییدشده همین گروه مجاز است.")
            return True
        target_id, _target_message_id = _target_id(message)
        if target_id is None:
            _reply(bot, chat_id, message.get("message_id"),
                   "⚠️ ابتدا روی پیام شخص موردنظر ریپلای کن و سپس فرمان تنظیم سوژه را بفرست.")
            return True
        if str(target_id) == str(uid):
            _reply(bot, chat_id, message.get("message_id"),
                   "ℹ️ برای جلوگیری از تنظیم ناخواسته، سوژه خودت را از این فرمان تنظیم نکن.")
            return True
        _ensure()
        with connect() as db:
            if action == "set":
                if not label or len(label) > 40 or not re.fullmatch(r"[\w\s‌ـ.!؟،-]+", label, re.UNICODE):
                    _reply(bot, chat_id, message.get("message_id"),
                           "⚠️ متن سوژه باید ۱ تا ۴۰ نویسه و فقط شامل متن ساده باشد.")
                    return True
                db.execute(
                    """INSERT INTO mg_group_topics(chat_id,user_id,label,created_by,updated_at)
                       VALUES(?,?,?,?,CURRENT_TIMESTAMP)
                       ON CONFLICT(chat_id,user_id) DO UPDATE SET
                       label=excluded.label,created_by=excluded.created_by,
                       updated_at=CURRENT_TIMESTAMP""",
                    (str(chat_id), str(target_id), label, str(uid)),
                )
                _reply(bot, chat_id, message.get("message_id"),
                       f"✅ سوژه خودکار برای کاربر <code>{html.escape(str(target_id))}</code> ذخیره شد.\n"
                       f"🏷️ متن ریپلای: <b>{html.escape(label)}</b>")
            elif action == "remove":
                cursor = db.execute(
                    "DELETE FROM mg_group_topics WHERE chat_id=? AND user_id=?",
                    (str(chat_id), str(target_id)),
                )
                if cursor.rowcount:
                    result = "✅ سوژه خودکار این کاربر حذف شد."
                else:
                    result = "ℹ️ برای این کاربر سوژه‌ای ثبت نشده است."
                _reply(bot, chat_id, message.get("message_id"), result)
            else:
                row = db.execute(
                    "SELECT label FROM mg_group_topics WHERE chat_id=? AND user_id=?",
                    (str(chat_id), str(target_id)),
                ).fetchone()
                result = (f"🏷️ سوژه فعلی: <b>{html.escape(row['label'])}</b>"
                          if row else "ℹ️ برای این کاربر سوژه‌ای ثبت نشده است.")
                _reply(bot, chat_id, message.get("message_id"), result)
        return True

    if uid is None or sender.get("is_bot") or not message.get("message_id"):
        return False
    if raw.startswith("/"):
        return False
    try:
        _ensure()
        with connect() as db:
            row = db.execute(
                "SELECT label FROM mg_group_topics WHERE chat_id=? AND user_id=?",
                (str(chat_id), str(uid)),
            ).fetchone()
        if not row:
            return False
        label = html.escape(str(row["label"]))
        _reply(bot, chat_id, message.get("message_id"), f"🏷️ <b>{label}</b>")
        return False
    except Exception:
        log.exception("Automatic topic reply failed (chat_id=%s, user_id=%s)", chat_id, uid)
        return False
