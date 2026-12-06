"""VIP custom phrase filters for MASIH GUARD.

Group administrators can maintain a bounded per-group blocklist and allowlist.
Allowlisted phrases bypass only this custom rule; built-in safety filters still run.
"""
import html
import re
import unicodedata

from advanced_group_features import group_vip_active
from database import get_group_settings, set_group_settings
from moderation_service import is_group_admin

MAX_TERMS = 100
MAX_TERM_LENGTH = 80
COMMANDS = (
    "افزودن واژه ممنوع",
    "حذف واژه ممنوع",
    "افزودن واژه مجاز",
    "حذف واژه مجاز",
    "فهرست فیلتر سفارشی",
)


def normalize_term(value):
    value = unicodedata.normalize("NFKC", str(value or ""))
    value = value.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    return " ".join(value.replace("ي", "ی").replace("ك", "ک").casefold().split())


def _read(chat_id):
    settings = get_group_settings(chat_id)
    config = settings.get("vip_custom_filter", {}) if isinstance(settings, dict) else {}
    if not isinstance(config, dict):
        config = {}
    result = {}
    for key in ("blocked", "allowed"):
        raw = config.get(key, [])
        values = []
        if isinstance(raw, list):
            seen = set()
            for item in raw[:MAX_TERMS]:
                if not isinstance(item, str):
                    continue
                clean = item.strip()[:MAX_TERM_LENGTH]
                normalized = normalize_term(clean)
                if clean and normalized and normalized not in seen:
                    values.append(clean)
                    seen.add(normalized)
        result[key] = values
    return result


def _write(chat_id, config):
    settings = get_group_settings(chat_id)
    if not isinstance(settings, dict):
        settings = {}
    settings["vip_custom_filter"] = config
    set_group_settings(chat_id, settings)


def custom_violation(chat_id, text):
    """Return the matching blocked phrase, unless an explicit allow phrase matches."""
    config = _read(chat_id)
    if not config["blocked"]:
        return None
    if not group_vip_active(chat_id):
        return None
    normalized = normalize_term(text)
    if not normalized:
        return None
    if any(normalize_term(term) in normalized for term in config["allowed"]):
        return None
    for term in config["blocked"]:
        if normalize_term(term) in normalized:
            return term
    return None


def handle_vip_filter_command(bot, message):
    chat = message.get("chat") or {}
    if chat.get("type") not in ("group", "supergroup"):
        return False
    text = str(message.get("text") or "").strip()
    normalized = normalize_term(text)
    if not any(normalized == normalize_term(command) or normalized.startswith(normalize_term(command) + " ") for command in COMMANDS):
        return False

    sender = message.get("from") or message.get("from_user") or {}
    uid = sender.get("id")
    chat_id = chat.get("id")
    if uid is None or chat_id is None:
        return True
    if is_group_admin(bot, chat_id, uid) is not True:
        bot.send_message(chat_id, "⛔ این تنظیم فقط برای مدیر تأییدشده همین گروه است.")
        return True
    if not group_vip_active(chat_id):
        bot.send_message(chat_id, "👑 فیلتر واژه‌های سفارشی مخصوص اشتراک فعال VIP است. برای فعال‌سازی از بخش پشتیبانی درخواست ثبت کن.")
        return True

    match = re.match(r"^(افزودن واژه ممنوع|حذف واژه ممنوع|افزودن واژه مجاز|حذف واژه مجاز)\s+(.+)$", text, flags=re.IGNORECASE)
    if not match:
        config = _read(chat_id)
        blocked = "، ".join(config["blocked"]) or "—"
        allowed = "، ".join(config["allowed"]) or "—"
        bot.send_message(
            chat_id,
            "『 <b>فیلتر سفارشی VIP</b> 』\n"
            "➖ واژه‌های ممنوع: " + html.escape(blocked) + "\n"
            "➕ واژه‌های مجاز: " + html.escape(allowed) + "\n\n"
            "افزودن: <code>افزودن واژه ممنوع نمونه</code>\n"
            "حذف: <code>حذف واژه ممنوع نمونه</code>\n"
            "عبارت مجاز: <code>افزودن واژه مجاز نمونه</code>",
            parse_mode="HTML",
        )
        return True

    action, raw_term = match.groups()
    term = " ".join(raw_term.split()).strip()
    if len(term) > MAX_TERM_LENGTH or len(term) < 2:
        bot.send_message(chat_id, "⚠️ عبارت باید بین ۲ تا ۸۰ نویسه باشد.")
        return True
    if any(ord(ch) < 32 for ch in term):
        bot.send_message(chat_id, "⚠️ عبارت واردشده معتبر نیست.")
        return True

    config = _read(chat_id)
    bucket = "blocked" if "ممنوع" in action else "allowed"
    key = normalize_term(term)
    existing = {normalize_term(item) for item in config[bucket]}
    if action.startswith("افزودن"):
        if key in existing:
            bot.send_message(chat_id, "ℹ️ این عبارت از قبل ثبت شده است.")
            return True
        if len(config[bucket]) >= MAX_TERMS:
            bot.send_message(chat_id, "⚠️ سقف ۱۰۰ عبارت برای این فهرست تکمیل شده است.")
            return True
        config[bucket].append(term)
        _write(chat_id, config)
        bot.send_message(chat_id, "✅ عبارت به فهرست " + ("ممنوع" if bucket == "blocked" else "مجاز") + " اضافه شد.")
    else:
        filtered = [item for item in config[bucket] if normalize_term(item) != key]
        if len(filtered) == len(config[bucket]):
            bot.send_message(chat_id, "ℹ️ این عبارت در فهرست پیدا نشد.")
            return True
        config[bucket] = filtered
        _write(chat_id, config)
        bot.send_message(chat_id, "✅ عبارت از فهرست حذف شد.")
    return True


def handle_vip_emergency_command(bot, message):
    """Enable or disable the temporary stricter VIP emergency moderation profile."""
    chat = message.get("chat") or {}
    if chat.get("type") not in ("group", "supergroup"):
        return False
    text = normalize_term(message.get("text") or "")
    commands = {
        "حالت اضطراری روشن": True,
        "فعال‌سازی حالت اضطراری": True,
        "فعال سازی حالت اضطراری": True,
        "حالت اضطراری خاموش": False,
        "غیرفعال‌سازی حالت اضطراری": False,
        "غیرفعال سازی حالت اضطراری": False,
    }
    is_status = text == "وضعیت حالت اضطراری"
    if text not in commands and not is_status:
        return False
    sender = message.get("from") or message.get("from_user") or {}
    uid, chat_id = sender.get("id"), chat.get("id")
    if uid is None or chat_id is None:
        return True
    if is_group_admin(bot, chat_id, uid) is not True:
        bot.send_message(chat_id, "⛔ این تنظیم فقط برای مدیر تأییدشده همین گروه است.")
        return True
    if not group_vip_active(chat_id):
        bot.send_message(chat_id, "👑 حالت اضطراری پیشرفته مخصوص اشتراک فعال VIP است.")
        return True
    settings = get_group_settings(chat_id)
    enabled = bool(settings.get("vip_emergency_mode"))
    if not is_status:
        enabled = commands[text]
        settings["vip_emergency_mode"] = enabled
        set_group_settings(chat_id, settings)
    bot.send_message(
        chat_id,
        "『 <b>محافظت اضطراری VIP</b> 』\n"
        + ("🛡️ <b>فعال است.</b> آستانه ضدفلود سخت‌گیرانه‌تر شده و محافظ‌های حساس تقویت شده‌اند." if enabled
           else "⏸ <b>غیرفعال است.</b> تنظیمات عادی گروه برقرار است."),
        parse_mode="HTML",
    )
    return True
