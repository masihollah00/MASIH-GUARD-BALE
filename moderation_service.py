"""Group moderation, per-group trial and 200-style font replies for Bale."""
import html
import re
import time
from datetime import datetime
from database import group_trial_status
from config import TIMEZONE
from font_service import font_variants

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_ADMIN_CACHE = {}


def _norm(value):
    return str(value or "").translate(_DIGITS).replace("ي", "ی").replace("ك", "ک").strip().casefold()


def _is_group(chat):
    return (chat or {}).get("type") in ("group", "supergroup")


def _admin(bot, chat_id, user_id):
    key = (str(chat_id), str(user_id))
    now = time.monotonic()
    cached = _ADMIN_CACHE.get(key)
    if cached and cached[0] > now:
        return cached[1]
    try:
        member = bot.get_chat_member(chat_id, user_id)
        if not isinstance(member, dict):
            return None
        status = member.get("status") or member.get("role")
        if isinstance(status, dict):
            status = status.get("status") or status.get("name") or status.get("role")
        normalized_status = str(status).casefold().split(".")[-1]
        allowed = normalized_status in ("administrator", "admin", "creator", "owner")
        _ADMIN_CACHE[key] = (now + 20, allowed)
        return allowed
    except Exception:
        return None


def _target(message):
    reply = message.get("reply_to_message") or message.get("reply_to") or {}
    sender = reply.get("from") or reply.get("from_user") or reply.get("sender") or {}
    uid = sender.get("id")
    if uid is None:
        return None, None
    return str(uid), sender


def _say(bot, chat_id, text, reply_to=None):
    payload = {"parse_mode": "HTML"}
    if reply_to is not None:
        payload["reply_to_message_id"] = reply_to
    try:
        return bot.send_message(chat_id, text, **payload)
    except Exception:
        payload.pop("reply_to_message_id", None)
        return bot.send_message(chat_id, text, **payload)


def _group_trial(bot, chat, sender):
    active, until, started = group_trial_status(
        chat.get("id"), chat.get("title", ""),
        (sender or {}).get("id", ""),
    )
    if not active:
        _say(
            bot, chat["id"],
            "⛔ <b>دوره رایگان این گروه به پایان رسیده است.</b>\n"
            "این گروه ۳۰ روز فرصت رایگان خود را استفاده کرده است. برای تمدید اشتراک گروه با مالک ربات تماس بگیرید.",
        )
        return False
    return True


def _minutes(text):
    value = _norm(text)
    if value in ("رفع سکوت", "آزاد", "آزادش کن", "unmute"):
        return None
    match = re.search(r"(?:سکوت|ساکت|mute)\s*(\d{1,12})", value)
    if not match:
        return 10 if any(term in value for term in ("سکوت", "ساکت", "mute")) else None
    number = int(match.group(1))
    # Bale/Telegram-compatible APIs commonly treat >366 days as permanent.
    # Cap below that boundary so a long timed mute never becomes a permanent mute.
    return max(1, min(527_039, number))


def _send_fonts(bot, chat_id, raw_text):
    raw_text = (raw_text or "").strip()
    if not raw_text:
        _say(bot, chat_id, "🔤 متن یا نام موردنظرت را بعد از «فونت» بنویس.\nمثال: <code>فونت مسیح</code>")
        return True
    variants = font_variants(raw_text[:80])
    if len(variants) != 200:
        raise RuntimeError(f"Expected 200 font variants, got {len(variants)}")
    _say(bot, chat_id, f"🎨 <b>۲۰۰ مدل فونت برای «{html.escape(raw_text[:80])}»</b>\nهر نمونه داخل کادر جداگانه قابل کپی است.")
    for page in range(20):
        lines = [f"🔹 <b>بخش {page+1}/20</b>"]
        for index, (name, value) in enumerate(variants[page*10:(page+1)*10], page*10+1):
            lines.append(f"{index}. <b>{html.escape(name)}</b>\n<code>{html.escape(value)}</code>")
        _say(bot, chat_id, "\n".join(lines))
        time.sleep(0.2)
    return True


def ensure_group_trial(bot, message):
    chat = message.get("chat") or {}
    if not _is_group(chat):
        return True
    sender = message.get("from") or message.get("from_user") or {}
    return _group_trial(bot, chat, sender)


def handle_private_font_message(bot, message):
    chat = message.get("chat") or {}
    if chat.get("type") != "private":
        return False
    text = (message.get("text") or "").strip()
    match = re.fullmatch(r"(?:فونت|font)(?:\s+(.+))?", text, flags=re.IGNORECASE)
    if not match:
        return False
    _send_fonts(bot, chat.get("id"), match.group(1) or "")
    return True


def handle_group_message(bot, message):
    chat = message.get("chat") or {}
    sender = message.get("from") or message.get("from_user") or {}
    if not _is_group(chat):
        return False
    text = (message.get("text") or "").strip()
    if not text:
        return False
    normalized = _norm(text)
    uid = sender.get("id")
    chat_id = chat.get("id")
    if uid is None or chat_id is None:
        return False

    # The 200-style formatter is available to every group member.
    font_match = re.fullmatch(r"(?:فونت|font)(?:\s+(.+))?", text, flags=re.IGNORECASE)
    if font_match:
        if not _group_trial(bot, chat, sender):
            return True
        _send_fonts(bot, chat_id, font_match.group(1) or "")
        return True

    is_link_request = normalized in ("لینک", "لینک گروه", "لینک دعوت", "لینکگروه", "لینک ربات", "لینک همین گروه", "لینک گروه رو بده", "لینک گروه بده", "لینک همین گپ", "لینک گپ", "invite", "group link")
    mute_minutes = _minutes(normalized)
    is_mute = mute_minutes is not None
    is_ban = normalized in ("بن", "بن کن", "مسدود", "ban", "/ban")
    is_kick = normalized in ("اخراج", "اخراج کن", "بنداز بیرون", "kick", "/kick")
    is_unmute = normalized in ("رفع سکوت", "آزاد", "آزادش کن", "unmute")
    if not (is_link_request or is_mute or is_ban or is_kick or is_unmute):
        return False
    # Group trial is per chat, not per member; ordinary chat messages are not blocked.
    if not _group_trial(bot, chat, sender):
        return True

    actor_admin = _admin(bot, chat_id, uid)
    if actor_admin is not True:
        _say(bot, chat_id, "⛔ این فرمان فقط برای مدیران تأییدشدهٔ همین گروه فعال است؛ اگر بررسی مدیران در API بله در دسترس نباشد، فرمان اجرا نمی‌شود.")
        return True

    if is_link_request:
        try:
            chat_info = bot.get_chat(chat_id)
            link = chat_info.get("invite_link") if isinstance(chat_info, dict) else None
            if not link:
                try:
                    result = bot.create_chat_invite_link(chat_id, name="MASIH GUARD")
                except Exception:
                    result = bot.export_chat_invite_link(chat_id)
                link = result.get("invite_link") if isinstance(result, dict) else result
            if not link:
                raise RuntimeError("No invite link returned")
            _say(bot, chat_id, f"🔗 <b>لینک دعوت گروه</b>\n<code>{html.escape(str(link))}</code>")
        except Exception:
            _say(bot, chat_id, "⚠️ دریافت لینک ممکن نشد. ربات باید مجوز ساخت/مدیریت لینک دعوت را داشته باشد.")
        return True

    target_id, target = _target(message)
    if not target_id:
        _say(bot, chat_id, "برای این فرمان، روی پیام شخص موردنظر ریپلای کن و سپس فرمان را بفرست.")
        return True
    if target_id == str(uid):
        _say(bot, chat_id, "این عملیات روی خود مدیر اجرا نمی‌شود.")
        return True
    target_admin = _admin(bot, chat_id, target_id)
    if target_admin is None:
        _say(bot, chat_id, "⚠️ وضعیت مدیریتی عضو از API بله تأیید نشد؛ برای جلوگیری از اقدام اشتباه، عملیات متوقف شد.")
        return True
    if target_admin is True:
        _say(bot, chat_id, "⛔ برای حفاظت از مدیران، این فرمان روی مدیر یا مالک گروه اجرا نمی‌شود.")
        return True

    target_name = html.escape(str(target.get("first_name") or target.get("username") or target_id)[:80])
    try:
        if is_mute:
            until = int(time.time()) + mute_minutes * 60
            permissions = {
                "can_send_messages": False,
                "can_send_media_messages": False,
                "can_send_other_messages": False,
                "can_add_web_page_previews": False,
            }
            bot.restrict_chat_member(chat_id, target_id, permissions, until_date=until)
            hours, rem = divmod(mute_minutes, 60)
            duration = f"{hours} ساعت و {rem} دقیقه" if hours else f"{mute_minutes} دقیقه"
            _say(
                bot, chat_id,
                "🔇 <b>حکم سکوت صادر شد</b>\n"
                f"👤 عضو: <b>{target_name}</b>\n"
                f"⏳ مدت: <b>{mute_minutes:,} دقیقه</b> ({duration})\n"
                f"🛡️ صادرکننده: <b>{html.escape(str(sender.get('first_name') or 'مدیر'))}</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "این محدودیت با پایان زمان تعیین‌شده منقضی می‌شود.\nحداکثر زمان قابل اعمال در این نسخه ۵۲۷٬۰۳۹ دقیقه است.",
            )
        elif is_ban:
            bot.ban_chat_member(chat_id, target_id)
            _say(bot, chat_id, f"⛔ <b>عضو مسدود شد</b>\n👤 {target_name}\n🛡️ توسط مدیر گروه.")
        elif is_kick:
            bot.ban_chat_member(chat_id, target_id)
            try:
                bot.unban_chat_member(chat_id, target_id, only_if_banned=True)
                _say(bot, chat_id, f"🚪 <b>عضو از گروه اخراج شد</b>\n👤 {target_name}\nامکان ورود مجدد با لینک دعوت وجود دارد.")
            except Exception:
                _say(bot, chat_id, f"⚠️ عضو {target_name} از گروه خارج شد، اما رفع بن خودکار تأیید نشد؛ مدیر باید وضعیت مسدودی را بررسی کند.")
        elif is_unmute:
            permissions = {
                "can_send_messages": True,
                "can_send_media_messages": True,
                "can_send_other_messages": True,
                "can_add_web_page_previews": True,
            }
            bot.restrict_chat_member(chat_id, target_id, permissions)
            _say(bot, chat_id, f"🔊 <b>محدودیت سکوت برداشته شد</b>\n👤 {target_name}")
    except Exception:
        _say(
            bot, chat_id,
            "⚠️ عملیات انجام نشد. دسترسی مدیریتی ربات یا پشتیبانی API بله برای این عملیات را بررسی کنید.",
        )
    return True


def is_group_admin(bot, chat_id, user_id):
    """Return True/False when Bale confirms the member role, otherwise None."""
    return _admin(bot, chat_id, user_id)
