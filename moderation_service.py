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




# Content moderation is applied to group messages before command handling.
_DUPLICATES = {}
_MOD_NOTICE = {}
_FLOOD = {}
_FLOOD_NOTICE = {}
_BAD_LANGUAGE = (
    "احمق", "بی شعور", "بی‌شعور", "عوضی", "کثافت", "حرومزاده",
    "بی ادب", "بی‌ادب", "گمشو", "خفه شو", "گوه", "کسکش",
)
_ADULT_TERMS = (
    "پورن", "porn", "xxx", "سکسی", "سکس", "فیلم مستهجن",
    "عکس مستهجن", "محتوای بزرگسال", "۱۸+", "18+", "نود",
    "برهنه", "لخت", "فیلم غیراخلاقی",
)
_AD_TERMS = (
    "تبلیغ", "تبليغ", "فروش ویژه", "فروش فوری", "تبلیغات رایگان",
    "سابسکرایب کنید", "فالو کنید", "کسب درآمد تضمینی", "درآمد میلیونی",
    "کانال من", "پیج من", "ثبت سفارش", "پورسانت ویژه",
)
_URL_RE = re.compile(r"(?:https?://|www\.|t\.me/|telegram\.me/|bale\.ai/|ble\.ir/)", re.I)


def _message_id(message):
    return message.get("message_id") or message.get("id")


def _remove_message(bot, chat_id, message):
    message_id = _message_id(message)
    if message_id is None:
        return False
    try:
        bot.delete_message(chat_id, message_id)
        return True
    except Exception:
        return False


def moderate_group_content(bot, message):
    """Apply configured per-group locks, then the built-in content filters."""
    chat = message.get("chat") or {}
    if not _is_group(chat):
        return False

    # Group administrators are exempt from member content locks.
    sender = message.get("from") or message.get("from_user") or {}
    actor_is_admin = _admin(bot, chat.get("id"), sender.get("id")) is True
    if not actor_is_admin:
        from database import get_group_settings
        from group_controls import locked_content_reason
        settings = get_group_settings(chat.get("id"))
        locks = settings.get("locks") if isinstance(settings.get("locks"), dict) else {}
        lock_reason = locked_content_reason(message, locks)
        if lock_reason:
            deleted = _remove_message(bot, chat.get("id"), message)
            labels = {
                "all_lock": "قفل کلی گروه",
                "link": "قفل لینک",
                "photo": "قفل عکس",
                "video": "قفل ویدئو",
                "animation": "قفل گیف",
                "sticker": "قفل استیکر",
                "voice": "قفل ویس",
                "audio": "قفل صوت و موسیقی",
                "document": "قفل فایل",
                "forward": "قفل فوروارد",
                "contact": "قفل مخاطب",
                "location": "قفل موقعیت مکانی",
                "poll": "قفل نظرسنجی",
                "text": "قفل پیام متنی",
            }
            status = "حذف شد." if deleted else "شناسایی شد؛ برای حذف پیام، مجوز حذف لازم است."
            _say(bot, chat.get("id"), f"🛡️ پیام به دلیل <b>{labels.get(lock_reason, 'محدودیت گروه')}</b> {status}")
            return True
    """Delete profanity, adult-content references, advertisements and repeated text."""
    chat = message.get("chat") or {}
    if not _is_group(chat):
        return False
    # Inspect attached photos/videos when the vision service is configured.
    if message.get("photo") or message.get("video") or message.get("animation"):
        try:
            from vision_moderation import inspect_message
            unsafe_media = inspect_message(bot, message)
            if unsafe_media:
                deleted = _remove_message(bot, chat.get("id"), message)
                _say(bot, chat.get("id"),
                     "🛡 محتوای تصویری نامناسب شناسایی شد و " + ("حذف شد." if deleted else "برای حذف به مجوز ربات نیاز دارد."))
                return True
        except Exception:
            # Text moderation must continue even if optional image analysis is unavailable.
            import logging
            logging.getLogger("masih-moderation").exception("Image/video moderation unavailable")
    # Do not interfere with slash commands such as /mafia and moderation commands.
    raw_text = (message.get("text") or message.get("caption") or "").strip()
    # Commands skip keyword matching, but still pass through the flood limiter.
    normalized = "" if raw_text.startswith("/") else _norm(raw_text)
    reason = None

    if normalized and any(term in normalized for term in _ADULT_TERMS):
        reason = "adult_content"
    elif normalized and any(term in normalized for term in _BAD_LANGUAGE):
        reason = "profanity"
    elif normalized and (any(term in normalized for term in _AD_TERMS) or (
        _URL_RE.search(normalized) and (
            __import__("database").get_group_settings(chat.get("id")).get("locks", {}).get("link", True)
        )
    )):
        reason = "advertising"

    now = time.monotonic()
    sender = message.get("from") or message.get("from_user") or {}
    sender_id = str(sender.get("id") or "unknown")
    cache_key = f"{chat.get('id')}:{sender_id}"
    key_text = re.sub(r"\s+", " ", normalized)
    if reason is None and key_text and len(key_text) >= 5:
        previous = _DUPLICATES.get(cache_key)
        # Only repeated identical messages by the same sender are duplicates.
        if previous and previous[0] == key_text and now - previous[1] <= 20:
            reason = "duplicate"
        _DUPLICATES[cache_key] = (key_text, now)

    if reason is None:
        # Conservative flood threshold: rapid bursts only; normal conversations are untouched.
        recent = [stamp for stamp in _FLOOD.get(cache_key, []) if now - stamp <= 6]
        recent.append(now)
        _FLOOD[cache_key] = recent
        if len(recent) > 8:
            reason = "flood"

    # Bound process-local anti-spam caches.
    if len(_DUPLICATES) > 4000:
        _DUPLICATES.clear()
    if len(_FLOOD) > 4000:
        _FLOOD.clear()

    if reason is None:
        return False

    deleted = _remove_message(bot, chat.get("id"), message)
    labels = {
        "adult_content": "محتوای نامناسب",
        "profanity": "توهین و الفاظ نامناسب",
        "advertising": "تبلیغات و لینک غیرمجاز",
        "duplicate": "پیام تکراری",
        "flood": "ارسال پشت‌سرهم پیام‌ها",
    }
    # Avoid flooding the group with a warning for every message in a spam burst.
    notice_key = str(chat.get("id"))
    last_notice = _MOD_NOTICE.get(notice_key, 0)
    if now - last_notice >= 8:
        try:
            status = "حذف شد" if deleted else "شناسایی شد؛ برای حذف، دسترسی حذف پیام لازم است"
            _say(bot, chat.get("id"), f"🛡 پیام به دلیل {labels[reason]} {status}.")
            _MOD_NOTICE[notice_key] = now
        except Exception:
            pass
    # Stop further command/assistant processing even if Bale refused deletion.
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
