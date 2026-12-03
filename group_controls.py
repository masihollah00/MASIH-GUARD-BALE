"""Natural-language group locks and title controls for MASIH GUARD BALE.

All state is stored in the existing groups.settings_json column. Commands are
accepted only from an administrator confirmed by Bale; an unavailable role
lookup fails closed for configuration changes and fails open for moderation.
"""
import html
import re

from database import get_group_settings, set_group_settings
from moderation_service import is_group_admin

DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

LOCKS = {
    "link": ("لینک", "لینک‌ها", "لینک ها", "لینک تبلیغاتی", "url"),
    "photo": ("عکس", "تصویر", "عکس‌ها", "تصاویر", "photo"),
    "video": ("ویدیو", "ویدئو", "فیلم", "video"),
    "animation": ("گیف", "gif", "انیمیشن"),
    "sticker": ("استیکر", "شکلک", "sticker"),
    "voice": ("ویس", "پیام صوتی", "voice"),
    "audio": ("آهنگ", "موزیک", "صوت", "فایل صوتی", "audio"),
    "document": ("فایل", "سند", "داکیومنت", "document"),
    "forward": ("فوروارد", "پیام فورواردی", "forward"),
    "contact": ("مخاطب", "شماره تماس", "contact"),
    "location": ("موقعیت", "لوکیشن", "location"),
    "poll": ("نظرسنجی", "رأی‌گیری", "رای گیری", "poll"),
    "text": ("متن", "پیام متنی", "text"),
}
LOCK_LABELS = {
    "link": "لینک", "photo": "عکس", "video": "ویدئو", "animation": "گیف",
    "sticker": "استیکر", "voice": "ویس", "audio": "صوت و موسیقی",
    "document": "فایل", "forward": "فوروارد", "contact": "مخاطب",
    "location": "موقعیت مکانی", "poll": "نظرسنجی", "text": "پیام متنی",
}
MESSAGE_FIELDS = {
    "photo": ("photo",), "video": ("video",), "animation": ("animation",),
    "sticker": ("sticker",), "voice": ("voice",), "audio": ("audio",),
    "document": ("document",), "contact": ("contact",),
    "location": ("location", "venue"), "poll": ("poll",),
}
ALL_LOCK_KEYS = tuple(LOCK_LABELS)


def normalize(value):
    return str(value or "").translate(DIGITS).replace("ي", "ی").replace("ك", "ک").casefold().strip()


def _send(bot, chat_id, text):
    return bot.send_message(chat_id, text, parse_mode="HTML")


def _lock_config(chat_id):
    settings = get_group_settings(chat_id)
    locks = settings.get("locks")
    return locks if isinstance(locks, dict) else {}


def _save_locks(chat_id, locks):
    settings = get_group_settings(chat_id)
    settings["locks"] = dict(locks)
    set_group_settings(chat_id, settings)


def _parse_title_command(text):
    value = normalize(text)
    patterns = (
        r"^(?:تغییر نام گروه|تغییر اسم گروه|اسم گروه(?: رو| را)? عوض کن|نام گروه(?: رو| را)? تغییر بده|گروه رو نامگذاری کن)(?:\s+به)?\s*(.*)$",
        r"^(?:اسم گروه رو بذار|نام گروه را بگذار|اسم گروه بشه)\s+(.+)$",
    )
    for pattern in patterns:
        match = re.match(pattern, value)
        if match:
            title = (match.group(1) or "").strip(" \t:：")
            if title.startswith("به "):
                title = title[3:].strip()
            return title
    return None


def _parse_lock_command(text):
    value = normalize(text)
    if value in ("وضعیت قفل", "وضعیت قفل‌ها", "وضعیت قفل ها", "قفل‌ها", "قفل ها", "lock status"):
        return "status", None

    if value in ("قفل همه", "همه را قفل کن", "همه چی را قفل کن", "همه چیز را قفل کن", "بستن همه"):
        return "all_on", None
    if value in ("بازکردن همه", "باز کردن همه", "همه را باز کن", "همه قفل‌ها را باز کن", "همه قفل ها را باز کن", "رفع همه قفل‌ها", "رفع همه قفل ها"):
        return "all_off", None

    action = None
    remainder = value
    lock_patterns = (
        (r"^(?:قفل|ببند|ممنوع کن|مسدود کن)\s+", "on"),
        (r"^(?:بازکردن|باز کردن|رفع قفل|آزاد کردن|مجاز کن)\s+", "off"),
        (r"^باز\s+", "off"),
    )
    for pattern, selected_action in lock_patterns:
        match = re.match(pattern, value)
        if match:
            action = selected_action
            remainder = value[match.end():].strip()
            break

    if action is None:
        for suffix, selected_action in (
            (r"\s+(?:رو|را)?\s*(?:قفل کن|ببند|ممنوع کن)$", "on"),
            (r"\s+(?:رو|را)?\s*(?:باز کن|بازش کن|آزاد کن)$", "off"),
        ):
            match = re.match(r"^(.*?)" + suffix, value)
            if match:
                action = selected_action
                remainder = match.group(1).strip()
                break
    if action is None:
        return None

    remainder = re.sub(r"^(?:قفل)\s+", "", remainder).strip()
    remainder = re.sub(r"\s+(?:رو|را)$", "", remainder).strip()
    for key, aliases in LOCKS.items():
        if remainder in aliases:
            return action, key
    return None


def _status_text(locks):
    lines = ["🛡️ <b>وضعیت قفل‌های گروه</b>", "━━━━━━━━━━━━━━━━━━"]
    lines.append("🔒 قفل کلی: " + ("فعال" if locks.get("all_lock") else "خاموش"))
    # Link lock stays enabled by default to preserve the previous anti-link behavior.
    for key, label in LOCK_LABELS.items():
        default = key == "link"
        enabled = bool(locks.get(key, default))
        lines.append(f"{'🔒' if enabled else '🔓'} {label}: {'قفل' if enabled else 'باز'}")
    return "\n".join(lines)


def handle_group_control_message(bot, message):
    chat = message.get("chat") or {}
    if chat.get("type") not in ("group", "supergroup"):
        return False
    raw = str(message.get("text") or "").strip()
    if not raw:
        return False

    title = _parse_title_command(raw)
    lock_command = _parse_lock_command(raw)
    if title is None and lock_command is None:
        return False

    chat_id = chat.get("id")
    sender = message.get("from") or message.get("from_user") or {}
    user_id = sender.get("id")
    if chat_id is None or user_id is None:
        return True

    if is_group_admin(bot, chat_id, user_id) is not True:
        _send(bot, chat_id, "⛔ این تنظیم فقط برای مدیر تأییدشده همین گروه است. اگر بله نتواند مدیر بودن را تأیید کند، تغییری اعمال نمی‌شود.")
        return True

    if title is not None:
        if not title:
            _send(bot, chat_id, "✏️ نام جدید را هم بنویس. نمونه: <code>اسم گروه رو عوض کن به گروه دوستان</code>")
            return True
        if len(title) > 128:
            _send(bot, chat_id, "⚠️ نام گروه باید حداکثر ۱۲۸ نویسه باشد.")
            return True
        try:
            bot.set_chat_title(chat_id, title)
            _send(bot, chat_id, f"✅ نام گروه با موفقیت به <b>{html.escape(title)}</b> تغییر کرد.")
        except Exception:
            _send(bot, chat_id, "⚠️ تغییر نام انجام نشد. بررسی کن ربات در بله اجازه تغییر اطلاعات گروه را داشته باشد و نام جدید معتبر باشد.")
        return True

    action, key = lock_command
    locks = _lock_config(chat_id)
    if action == "status":
        _send(bot, chat_id, _status_text(locks))
        return True

    if action == "all_on":
        locks["all_lock"] = True
        for lock_key in ALL_LOCK_KEYS:
            locks[lock_key] = True
        _save_locks(chat_id, locks)
        _send(bot, chat_id, "🔒 <b>قفل کلی گروه فعال شد.</b> پیام‌های اعضای عادی، متن و محتوای رسانه‌ای حذف می‌شوند. مدیران همچنان می‌توانند فرمان‌های مدیریتی را اجرا کنند.")
        return True

    if action == "all_off":
        locks["all_lock"] = False
        for lock_key in ALL_LOCK_KEYS:
            locks[lock_key] = False
        _save_locks(chat_id, locks)
        _send(bot, chat_id, "🔓 <b>همه قفل‌های قابل‌کنترل غیرفعال شدند.</b> ارسال پیام و رسانه برای اعضا آزاد شد.")
        return True

    locks[key] = action == "on"
    _save_locks(chat_id, locks)
    label = LOCK_LABELS[key]
    if action == "on":
        _send(bot, chat_id, f"🔒 قفل <b>{label}</b> فعال شد. پیام‌های این نوع از اعضای عادی حذف می‌شوند.")
    else:
        _send(bot, chat_id, f"🔓 قفل <b>{label}</b> باز شد؛ ارسال {label} آزاد است.")
    return True


def locked_content_reason(message, locks):
    """Return a lock key when a message violates the group's configured locks."""
    if locks.get("all_lock"):
        return "all_lock"

    for key, fields in MESSAGE_FIELDS.items():
        if locks.get(key):
            if any(message.get(field) for field in fields):
                return key

    if locks.get("forward") and any(message.get(field) for field in (
        "forward_origin", "forward_from", "forward_from_chat", "forward_sender_name",
    )):
        return "forward"

    if locks.get("text") and (message.get("text") or message.get("caption")):
        return "text"

    if locks.get("link", True):
        raw = str(message.get("text") or message.get("caption") or "")
        if re.search(r"(?:https?://|www\.|t\.me/|telegram\.me/|bale\.ai/|ble\.ir/)", raw, re.I):
            return "link"
        for field in ("entities", "caption_entities"):
            for entity in message.get(field) or []:
                if entity.get("type") in ("url", "text_link"):
                    return "link"
    return None
