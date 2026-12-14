"""Group moderation, per-group trial and 200-style font replies for Bale."""
import html
import re
import time
import secrets
import logging
import uuid
from datetime import datetime, timedelta
from database import group_trial_status, connect
from config import TIMEZONE
from font_service import font_variants

_FONT_SESSIONS = {}
_LOGGER = logging.getLogger("masih-moderation")
from advanced_group_features import resolve_custom_alias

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


def _security_notice(bot, chat, title, member=None, reason="—", action="—", outcome="—", operator=None, reference=None):
    """Send a consistent, branded and truthful security event report."""
    member = member or {}
    chat = chat or {}
    member_name = str(member.get("first_name") or member.get("username") or "کاربر ناشناس")[:80]
    member_id = str(member.get("id") or "نامشخص")
    group_name = str(chat.get("title") or chat.get("id") or "گروه")[:100]
    operator_name = str(operator.get("first_name") or operator.get("username") or "سامانه")[:80] if operator else "سامانه امنیتی"
    lines = [
        "『 <b>MASIH GUARD</b> 』",
        "🛡️ <b>مرکز هوشمند امنیت گروه</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"🚨 <b>رویداد:</b> {html.escape(str(title))}",
        f"🏷️ <b>گروه:</b> {html.escape(group_name)}",
        f"👤 <b>عضو:</b> {html.escape(member_name)}",
        f"🆔 <b>شناسه:</b> <code>{html.escape(member_id)}</code>",
        f"📌 <b>علت:</b> {html.escape(str(reason))}",
        f"⚡ <b>اقدام:</b> {html.escape(str(action))}",
        f"📊 <b>نتیجه:</b> {html.escape(str(outcome))}",
        f"🧑‍💼 <b>مسئول:</b> {html.escape(operator_name)}",
    ]
    if reference is not None:
        lines.append(f"🧾 <b>شناسه پیگیری:</b> <code>{html.escape(str(reference))}</code>")
    lines.extend(["━━━━━━━━━━━━━━━━━━", "『 MASIH HACKRING 』"])
    return _say(bot, chat.get("id"), "\n".join(lines))


def _group_trial(bot, chat, sender):
    active, until, started = group_trial_status(
        chat.get("id"), chat.get("title", ""),
        (sender or {}).get("id", ""),
    )
    if not active:
        _say(
            bot, chat["id"],
            "⛔ <b>دوره رایگان این گروه به پایان رسیده است.</b>\n"
            "این گروه دوره آزمایشی سه‌روزه خود را به پایان رسانده است. برای تمدید دسترسی، با پشتیبانی ربات در ارتباط باشید.",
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


def _font_page_content(session, page):
    variants = session["variants"]
    start = page * 10
    lines = [
        f"🎨 <b>فونت‌های «{html.escape(session['text'])}»</b>",
        f"صفحه <b>{page + 1}/20</b> | نمونه‌های {start + 1} تا {min(start + 10, len(variants))}",
        "━━━━━━━━━━━━━━━━━━",
    ]
    for index, (name, value) in enumerate(variants[start:start + 10], start + 1):
        lines.append(f"<b>{index}. {html.escape(name)}</b>\n<code>{html.escape(value)}</code>")
    return "\n".join(lines)


def _font_page_keyboard(user_id, token, page):
    row = []
    if page > 0:
        row.append({"text": "⬅️ قبلی", "callback_data": f"mgfont:{user_id}:{token}:{page - 1}"})
    if page < 19:
        row.append({"text": "بعدی ➡️", "callback_data": f"mgfont:{user_id}:{token}:{page + 1}"})
    return {"inline_keyboard": [row] if row else []}


def _send_fonts(bot, chat_id, raw_text, user_id=None):
    raw_text = (raw_text or "").strip()
    if not raw_text:
        _say(bot, chat_id, "🔤 نام یا متن دلخواه خود را با حروف لاتین پس از واژه «فونت» بنویسید.\nنمونه: <code>فونت MASIH</code>")
        return True
    raw_text = raw_text[:80]
    variants = font_variants(raw_text)
    if len(variants) < 200:
        raise RuntimeError(f"Only {len(variants)} unique font styles could be generated")
    token = secrets.token_hex(4)
    session = {"user_id": str(user_id or ""), "chat_id": str(chat_id), "text": raw_text, "variants": variants[:200]}
    _FONT_SESSIONS[token] = session
    while len(_FONT_SESSIONS) > 500:
        _FONT_SESSIONS.pop(next(iter(_FONT_SESSIONS)))
    result = bot.send_message(
        chat_id,
        _font_page_content(session, 0),
        parse_mode="HTML",
        reply_markup=_font_page_keyboard(user_id, token, 0),
    )
    session["message_id"] = (result or {}).get("message_id") if isinstance(result, dict) else None
    return True


def handle_font_request(bot, message):
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    sender = message.get("from") or message.get("from_user") or {}
    user_id = sender.get("id")
    if chat_id is None or user_id is None:
        return False
    text = str(message.get("text") or "").strip()
    match = re.fullmatch(r"(?:فونت|font)(?:\s+(.+))?", text, flags=re.IGNORECASE)
    if not match:
        return False
    _send_fonts(bot, chat_id, match.group(1) or "", user_id=user_id)
    return True


def handle_font_callback(bot, callback):
    data = str(callback.get("data") or "")
    if not data.startswith("mgfont:"):
        return False
    callback_id = callback.get("id") or callback.get("callback_id") or callback.get("callback_query_id")
    actor = callback.get("from") or callback.get("from_user") or {}
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    parts = data.split(":")
    try:
        _, owner_id, token, page_raw = parts
        page = int(page_raw)
    except (ValueError, TypeError):
        if callback_id:
            try: bot.answer_callback(callback_id, "درخواست صفحه معتبر نیست.", show_alert=True)
            except Exception: pass
        return True
    session = _FONT_SESSIONS.get(token)
    if not session or str(actor.get("id")) != owner_id or session["user_id"] != owner_id:
        if callback_id:
            try: bot.answer_callback(callback_id, "این فهرست اعتبار ندارد یا برای حساب دیگری ساخته شده است؛ دوباره «فونت نام دلخواه» را ارسال کنید.", show_alert=True)
            except Exception: pass
        return True
    if page < 0 or page > 19 or str(chat.get("id")) != session["chat_id"]:
        if callback_id:
            try: bot.answer_callback(callback_id, "صفحه درخواستی معتبر نیست.", show_alert=True)
            except Exception: pass
        return True
    if callback_id:
        try: bot.answer_callback(callback_id)
        except Exception: pass
    message_id = message.get("message_id")
    if message_id is None:
        return True
    try:
        bot.edit_message_text(
            chat.get("id"), message_id, _font_page_content(session, page),
            parse_mode="HTML",
            reply_markup=_font_page_keyboard(owner_id, token, page),
        )
    except Exception:
        if callback_id:
            try: bot.answer_callback(callback_id, "نمایش این صفحه انجام نشد؛ لطفاً دوباره درخواست ساخت سبک نوشتاری را ارسال کنید.", show_alert=True)
            except Exception: pass
    return True


def handle_private_font_message(bot, message):
    # Backward-compatible public entry point; now works in groups and private chats.
    if (message.get("chat") or {}).get("type") != "private":
        return False
    return handle_font_request(bot, message)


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
_SLOWMODE = {}
_MOD_NOTICE = {}
_FLOOD = {}
_COMMAND_FLOOD = {}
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


def _duplicate_fingerprint(value):
    """Normalize text so spacing and punctuation variants share a fingerprint."""
    import unicodedata
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    value = value.translate(str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه"}))
    value = "".join(char for char in value if unicodedata.category(char) not in ("Mn", "Cf") and char != "ـ")
    return "".join(char for char in value if char.isalnum())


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


def _record_moderation_event(chat_id, user_id, rule, removed):
    """Persist minimal moderation metadata; never store the message body."""
    try:
        with connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS mg_moderation_events(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                rule TEXT NOT NULL,
                removed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS idx_mg_moderation_events_group_time ON mg_moderation_events(chat_id,created_at)")
            now = datetime.now().astimezone()
            db.execute(
                "INSERT INTO mg_moderation_events(chat_id,user_id,rule,removed,created_at) VALUES(?,?,?,?,?)",
                (str(chat_id), str(user_id or "unknown"), str(rule or "unknown"),
                 1 if removed else 0, now.isoformat()),
            )
            # Keep a bounded 30-day audit window; message contents are never retained.
            cutoff = (now - timedelta(days=30)).isoformat()
            db.execute("DELETE FROM mg_moderation_events WHERE datetime(created_at)<datetime(?)", (cutoff,))
    except Exception:
        _LOGGER.exception("Could not persist moderation event (chat_id=%s)", chat_id)

def _record_auto_violation(chat_id, user_id, message_id, reason):
    """Count distinct moderation events in a rolling 24-hour window."""
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mg_auto_moderation_strikes(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL,user_id TEXT NOT NULL,message_id TEXT NOT NULL,
            reason TEXT NOT NULL,created_at TEXT NOT NULL,
            UNIQUE(chat_id,user_id,message_id)
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_mg_auto_strikes_window ON mg_auto_moderation_strikes(chat_id,user_id,created_at)")
        now = datetime.now(TIMEZONE)
        cutoff = (now - timedelta(hours=24)).isoformat()
        if message_id is not None:
            db.execute(
                "INSERT OR IGNORE INTO mg_auto_moderation_strikes(chat_id,user_id,message_id,reason,created_at) VALUES(?,?,?,?,?)",
                (str(chat_id),str(user_id),str(message_id),str(reason),now.isoformat()),
            )
        db.execute("DELETE FROM mg_auto_moderation_strikes WHERE datetime(created_at)<datetime(?)", ((now - timedelta(days=7)).isoformat(),))
        row = db.execute(
            "SELECT COUNT(*) AS n FROM mg_auto_moderation_strikes WHERE chat_id=? AND user_id=? AND datetime(created_at)>=datetime(?)",
            (str(chat_id),str(user_id),cutoff),
        ).fetchone()
        return int(row["n"] or 0)


def _auto_moderation_setting_text(chat_id):
    from database import get_group_settings
    settings = get_group_settings(chat_id)
    enabled = bool(settings.get("mg_auto_moderation_strikes", False))
    return (
        "🛡️ <b>تنظیم اخطار خودکار تخلف</b>\n"
        f"وضعیت: <b>{'روشن' if enabled else 'خاموش'}</b>\n"
        "در حالت روشن، با ۳ تخلف ثبت‌شده و یکتا طی ۲۴ ساعت، سامانه تلاش می‌کند محدودیت سکوت ۱۰ دقیقه‌ای اعمال کند.\n"
        "این قابلیت به‌صورت پیش‌فرض خاموش است."
    )


def remove_profanity_silently(bot, message):
    """Delete profanity from any group sender without warnings or restrictions."""
    chat = message.get("chat") or {}
    if not _is_group(chat):
        return False
    raw_text = str(message.get("text") or message.get("caption") or "").strip()
    if not raw_text:
        return False
    try:
        from moderation_rules import detect_violation
        if detect_violation(message, {"profanity": True}) != "profanity":
            return False
        deleted = _remove_message(bot, chat.get("id"), message)
        _record_moderation_event(
            chat.get("id"),
            (message.get("from") or message.get("from_user") or {}).get("id"),
            "profanity",
            deleted,
        )
        if not deleted:
            _LOGGER.warning(
                "Profanity detected but deletion failed (chat_id=%s,message_id=%s)",
                chat.get("id"), _message_id(message),
            )
        # Deliberately do not warn, mute, strike, or send any group message.
        return True
    except Exception:
        _LOGGER.exception("Silent profanity moderation failed (chat_id=%s)", chat.get("id"))
        return False


def moderate_group_content(bot, message):
    """Apply configurable per-group anti-abuse filters before command handling."""
    chat = message.get("chat") or {}
    if not _is_group(chat):
        return False

    sender = message.get("from") or message.get("from_user") or {}
    # Admins bypass ordinary moderation, but the profanity filter still applies
    # when enabled so no group role becomes a profanity-filter escape hatch.
    is_admin = _admin(bot, chat.get("id"), sender.get("id")) is True

    from database import get_group_settings
    from moderation_rules import enabled_flags, detect_violation, label
    try:
        settings = get_group_settings(chat.get("id"))
    except Exception:
        # Keep the update loop alive if storage is temporarily unavailable;
        # use safe defaults until the database recovers.
        settings = {}
    flags = enabled_flags(settings)
    extra_filters = settings.get("moderation_extra_filters") if isinstance(settings, dict) else None
    if isinstance(extra_filters, dict):
        if "flood" in extra_filters:
            flags["flood"] = bool(extra_filters["flood"])
        flags["commands"] = bool(extra_filters.get("commands", True))
    else:
        # Preserve the established command-burst protection for groups without a preset.
        flags["commands"] = True
    strict_mode = bool(settings.get("strict_moderation_mode")) if isinstance(settings, dict) else False
    emergency_active = False
    try:
        if settings.get("vip_emergency_mode"):
            from vip_security_service import group_vip_active
            emergency_active = group_vip_active(chat.get("id"))
    except Exception:
        _LOGGER.exception("Could not verify VIP emergency-mode entitlement")
    if emergency_active:
        for key in ("link", "invite", "shortlink", "scam", "phishing", "fake_support",
                    "mention_spam", "commands", "flood", "duplicate"):
            flags[key] = True

    # Optional visual inspection requires the configured vision provider.
    if flags.get("adult") and (message.get("photo") or message.get("video") or message.get("animation")):
        try:
            from vision_moderation import inspect_message
            if inspect_message(bot, message):
                reason = "adult"
            else:
                reason = None
        except Exception:
            import logging
            logging.getLogger("masih-moderation").exception("Image/video moderation unavailable")
            reason = None
    else:
        reason = None

    media_locks = settings.get("moderation_media_locks") or {}
    if reason is None and not is_admin and isinstance(media_locks, dict):
        media_candidates = []
        if message.get("photo"): media_candidates.append("photo")
        if message.get("video"): media_candidates.append("video")
        if message.get("document") or message.get("audio"): media_candidates.append("file")
        if message.get("sticker"): media_candidates.append("sticker")
        if message.get("animation"): media_candidates.append("gif")
        if message.get("contact"): media_candidates.append("contact")
        if message.get("location") or message.get("venue"): media_candidates.append("location")
        if message.get("forward_origin") or message.get("forward_from") or message.get("forward_from_chat") or message.get("is_forwarded"):
            media_candidates.append("forward")
        media_kind = next((kind for kind in media_candidates if media_locks.get(kind)), None)
        if media_kind:
            reason = f"media_lock:{media_kind}"

    raw_text = (message.get("text") or message.get("caption") or "").strip()
    normalized = "" if raw_text.startswith("/") else _norm(raw_text)
    if reason is None and raw_text and not raw_text.startswith("/") and not is_admin:
        try:
            from vip_security_service import custom_violation
            if custom_violation(chat.get("id"), raw_text):
                reason = "custom_term"
        except Exception:
            _LOGGER.exception("VIP custom phrase filter unavailable")
    if reason is None:
        ad_exempt_users = {str(item) for item in settings.get("moderation_ad_exempt_users", [])}
        if sender.get("id") is not None and str(sender.get("id")) in ad_exempt_users:
            flags = dict(flags)
            flags["ads"] = False
            custom_ad_terms = []
        else:
            custom_ad_terms = settings.get("moderation_ad_terms", [])
        reason = detect_violation(message, flags, settings.get("moderation_allowed_domains", []), custom_ad_terms, settings.get("moderation_spam_limits", {}))
    if is_admin and reason != "profanity":
        return False

    now = time.monotonic()
    sender_id = str(sender.get("id") or "unknown")
    cache_key = f"{chat.get('id')}:{sender_id}"
    trusted_users = {str(item) for item in settings.get("moderation_trusted_users", [])}
    trusted_user = sender_id in trusted_users
    key_text = _duplicate_fingerprint(normalized)

    if reason is None and not trusted_user and flags.get("duplicate") and key_text and len(key_text) >= 5:
        try:
            duplicate_window = max(5, min(120, int(settings.get("moderation_duplicate_window_seconds", 20))))
        except (TypeError, ValueError):
            duplicate_window = 20
        if strict_mode:
            duplicate_window = min(duplicate_window, 12)
        if emergency_active:
            duplicate_window = min(duplicate_window, 10)
        previous = _DUPLICATES.get(cache_key)
        if previous and previous[0] == key_text and now - previous[1] <= duplicate_window:
            reason = "duplicate"
        _DUPLICATES[cache_key] = (key_text, now)

    if reason is None and not is_admin and not trusted_user and raw_text:
        try:
            slow_seconds = max(0, min(300, int(settings.get("moderation_slowmode_seconds", 0) or 0)))
        except (TypeError, ValueError):
            slow_seconds = 0
        if slow_seconds:
            previous_slow = _SLOWMODE.get(cache_key)
            if previous_slow is not None and now - previous_slow < slow_seconds:
                reason = "slowmode"
            else:
                _SLOWMODE[cache_key] = now

    if reason is None and not trusted_user and flags.get("flood"):
        try:
            flood_window = max(5, min(30, int(settings.get("moderation_flood_window_seconds", 6))))
            flood_limit = max(3, min(20, int(settings.get("moderation_flood_limit", 8))))
        except (TypeError, ValueError):
            flood_window, flood_limit = 6, 8
        if strict_mode:
            flood_window = min(flood_window, 6)
            flood_limit = min(flood_limit, 6)
        if emergency_active:
            flood_window = min(flood_window, 5)
            flood_limit = min(flood_limit, 5)
        recent = [stamp for stamp in _FLOOD.get(cache_key, []) if now - stamp <= flood_window]
        recent.append(now)
        _FLOOD[cache_key] = recent
        if len(recent) > flood_limit:
            reason = "flood"

    if reason is None and not trusted_user and flags.get("commands") and raw_text.startswith("/"):
        recent_commands = [stamp for stamp in _COMMAND_FLOOD.get(cache_key, []) if now - stamp <= 10]
        recent_commands.append(now)
        _COMMAND_FLOOD[cache_key] = recent_commands
        if len(recent_commands) > (5 if strict_mode else 8):
            reason = "commands"

    if len(_DUPLICATES) > 4000: _DUPLICATES.clear()
    if len(_SLOWMODE) > 4000: _SLOWMODE.clear()
    if len(_FLOOD) > 4000: _FLOOD.clear()
    if len(_COMMAND_FLOOD) > 4000: _COMMAND_FLOOD.clear()
    if reason is None:
        return False

    deleted = _remove_message(bot, chat.get("id"), message)
    _record_moderation_event(chat.get("id"), sender_id, reason, deleted)
    if reason == "profanity":
        # Profanity is deletion-only, including for group owners/admins and bot-authored updates.
        return True
    strike_count = None
    auto_restriction_applied = False
    if settings.get("mg_auto_moderation_strikes", False):
        try:
            strike_count = _record_auto_violation(chat.get("id"), sender_id, _message_id(message), reason)
            if strike_count >= 3 and strike_count % 3 == 0:
                try:
                    bot.restrict_chat_member(chat.get("id"), sender_id, {
                        "can_send_messages": False, "can_send_media_messages": False,
                        "can_send_other_messages": False, "can_add_web_page_previews": False,
                    }, until_date=int(time.time()) + 600)
                    auto_restriction_applied = True
                    _LOGGER.info("Automatic moderation restriction applied (chat_id=%s,user_id=%s,count=%s)", chat.get("id"), sender_id, strike_count)
                except Exception:
                    _LOGGER.exception("Automatic moderation restriction failed (chat_id=%s,user_id=%s)", chat.get("id"), sender_id)
        except Exception:
            _LOGGER.exception("Could not record automatic moderation strike (chat_id=%s,user_id=%s)", chat.get("id"), sender_id)
    now = time.monotonic()
    notice_key = str(chat.get("id"))
    if now - _MOD_NOTICE.get(notice_key, 0) >= 8:
        try:
            outcome = "پیام متخلف با موفقیت حذف شد." if deleted else "پیام شناسایی شد، اما حذف نشد؛ مجوز حذف پیام ربات را بررسی کنید."
            if strike_count is not None:
                outcome += f" پرونده ۲۴ ساعته: تخلف شماره {strike_count}."
                if auto_restriction_applied:
                    outcome += " محدودیت سکوت ۱۰ دقیقه‌ای نیز اعمال شد."
                elif strike_count >= 3 and strike_count % 3 == 0:
                    outcome += " اعمال محدودیت سکوت ناموفق بود؛ دسترسی مدیریتی ربات را بررسی کنید."
            _security_notice(bot, chat, "شناسایی تخلف امنیتی", member=sender, reason=label(reason), action="پاکسازی پیام متخلف" if deleted else "تلاش برای پاکسازی پیام", outcome=outcome, reference=_message_id(message))
            _MOD_NOTICE[notice_key] = now
        except Exception:
            pass
    return True

def _ensure_warning_table():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mg_moderation_warnings(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_mg_warnings_member ON mg_moderation_warnings(chat_id,user_id,id)")


def _warning_command(bot, chat, sender, target_id, target, action, reason=""):
    chat_id = chat.get("id")
    _ensure_warning_table()
    target_name = html.escape(str(target.get("first_name") or target.get("username") or target_id)[:80])
    if action == "show":
        with connect() as db:
            row = db.execute(
                "SELECT COUNT(*) AS n FROM mg_moderation_warnings WHERE chat_id=? AND user_id=?",
                (str(chat_id), str(target_id)),
            ).fetchone()
        count = int(row["n"] or 0)
        _say(bot, chat_id,
            "『 <b>MASIH GUARD</b> 』\n📋 <b>پرونده اخطار عضو</b>\n"
            f"👤 عضو: <b>{target_name}</b>\n🆔 شناسه: <code>{html.escape(str(target_id))}</code>\n"
            f"⚠️ مجموع اخطارهای ثبت‌شده: <b>{count}</b>\n"
            "📌 در اخطار سوم، محدودیت سکوت ۱۰ دقیقه‌ای به‌صورت خودکار تلاش می‌شود.")
        return True
    if action == "clear":
        with connect() as db:
            db.execute("DELETE FROM mg_moderation_warnings WHERE chat_id=? AND user_id=?",
                       (str(chat_id), str(target_id)))
        _say(bot, chat_id, f"『 <b>MASIH GUARD</b> 』\n✅ پرونده اخطارهای <b>{target_name}</b> پاک‌سازی شد.")
        return True
    with connect() as db:
        db.execute(
            "INSERT INTO mg_moderation_warnings(chat_id,user_id,actor_id,reason,created_at) VALUES(?,?,?,?,?)",
            (str(chat_id), str(target_id), str(sender.get("id") or ""), str(reason or "")[:240],
             datetime.now(TIMEZONE).isoformat()),
        )
        row = db.execute(
            "SELECT COUNT(*) AS n FROM mg_moderation_warnings WHERE chat_id=? AND user_id=?",
            (str(chat_id), str(target_id)),
        ).fetchone()
        count = int(row["n"] or 0)
    muted = False
    if count >= 3 and count % 3 == 0:
        try:
            bot.restrict_chat_member(chat_id, target_id, {
                "can_send_messages": False, "can_send_media_messages": False,
                "can_send_other_messages": False, "can_add_web_page_previews": False,
            }, until_date=int(time.time()) + 600)
            muted = True
        except Exception:
            _LOGGER.exception("Automatic warning escalation failed (chat_id=%s,user_id=%s)", chat_id, target_id)
    detail = html.escape(str(reason or "بدون توضیح")[:240])
    if count >= 3 and count % 3 == 0:
        escalation = "\n🔇 محدودیت سکوت ۱۰ دقیقه‌ای اعمال شد." if muted else "\n⚠️ اعمال سکوت از سوی API بله تأیید نشد."
    else:
        escalation = ""
    _say(bot, chat_id,
        "『 <b>MASIH GUARD</b> 』\n⚠️ <b>اخطار در پرونده عضو ثبت شد</b>\n"
        f"👤 عضو: <b>{target_name}</b>\n📌 علت: {detail}\n"
        f"📊 تعداد اخطارها: <b>{count}</b>{escalation}")
    return True


def _security_report_text(chat_id):
    """Build a privacy-conscious seven-day moderation summary for group admins."""
    from moderation_rules import label
    now = datetime.now().astimezone()
    day_start = (now - timedelta(days=1)).isoformat()
    week_start = (now - timedelta(days=7)).isoformat()
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mg_moderation_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL, rule TEXT NOT NULL,
            removed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
        )""")
        recent = db.execute(
            """SELECT COUNT(*) AS total,
                COALESCE(SUM(removed),0) AS removed,
                COUNT(DISTINCT user_id) AS members
               FROM mg_moderation_events
               WHERE chat_id=? AND datetime(created_at)>=datetime(?)""",
            (str(chat_id), day_start),
        ).fetchone()
        weekly = db.execute(
            """SELECT COUNT(*) AS total,
                COALESCE(SUM(removed),0) AS removed,
                COUNT(DISTINCT user_id) AS members
               FROM mg_moderation_events
               WHERE chat_id=? AND datetime(created_at)>=datetime(?)""",
            (str(chat_id), week_start),
        ).fetchone()
        rules = db.execute(
            """SELECT rule,COUNT(*) AS total,COALESCE(SUM(removed),0) AS removed
               FROM mg_moderation_events
               WHERE chat_id=? AND datetime(created_at)>=datetime(?)
               GROUP BY rule ORDER BY total DESC,rule ASC LIMIT 5""",
            (str(chat_id), week_start),
        ).fetchall()
    rule_lines = [
        f"• {html.escape(label(row['rule']))}: <b>{int(row['total'])}</b> مورد "
        f"| حذف موفق: <b>{int(row['removed'])}</b>"
        for row in rules
    ] or ["• در هفت روز اخیر تخلف ثبت‌شده‌ای وجود ندارد."]
    return "\n".join([
        "『 <b>MASIH GUARD</b> 』",
        "🛡️ <b>گزارش امنیتی گروه</b>",
        "━━━━━━━━━━━━━━━━━━",
        "<b>۲۴ ساعت اخیر</b>",
        f"• رویدادهای شناسایی‌شده: <b>{int(recent['total'])}</b>",
        f"• حذف موفق پیام‌ها: <b>{int(recent['removed'])}</b>",
        f"• اعضای یکتای درگیر: <b>{int(recent['members'])}</b>",
        "",
        "<b>۷ روز اخیر</b>",
        f"• رویدادهای شناسایی‌شده: <b>{int(weekly['total'])}</b>",
        f"• حذف موفق پیام‌ها: <b>{int(weekly['removed'])}</b>",
        f"• اعضای یکتای درگیر: <b>{int(weekly['members'])}</b>",
        "",
        "<b>پنج علت پرتکرار</b>",
        *rule_lines,
        "",
        "ℹ️ متن پیام‌ها و شناسه اعضا در این گزارش نمایش داده نمی‌شود؛ آمار فقط رویدادهای ثبت‌شده توسط ربات را پوشش می‌دهد.",
    ])



def _advertising_report_text(chat_id):
    """Return privacy-safe advertising moderation counts for one group."""
    now = datetime.now().astimezone()
    day_start = (now - timedelta(days=1)).isoformat()
    week_start = (now - timedelta(days=7)).isoformat()
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mg_moderation_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            user_id TEXT NOT NULL, rule TEXT NOT NULL,
            removed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
        )""")
        day = db.execute(
            """SELECT COUNT(*) AS total,COALESCE(SUM(removed),0) AS removed
               FROM mg_moderation_events WHERE chat_id=? AND rule='ads'
               AND datetime(created_at)>=datetime(?)""",
            (str(chat_id), day_start),
        ).fetchone()
        week = db.execute(
            """SELECT COUNT(*) AS total,COALESCE(SUM(removed),0) AS removed
               FROM mg_moderation_events WHERE chat_id=? AND rule='ads'
               AND datetime(created_at)>=datetime(?)""",
            (str(chat_id), week_start),
        ).fetchone()
    fa = lambda value: str(int(value or 0)).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
    return "\n".join([
        "『 <b>MASIH GUARD</b> 』",
        "📣 <b>گزارش هوشمند تبلیغات گروه</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"۲۴ ساعت اخیر: <b>{fa(day['total'])}</b> مورد شناسایی | <b>{fa(day['removed'])}</b> حذف موفق",
        f"۷ روز اخیر: <b>{fa(week['total'])}</b> مورد شناسایی | <b>{fa(week['removed'])}</b> حذف موفق",
        "ℹ️ فقط رویدادهای ثبت‌شده توسط ربات محاسبه می‌شوند؛ متن پیام‌ها یا اطلاعات اعضا نمایش داده نمی‌شود.",
    ])


def handle_group_message(bot, message):
    chat = message.get("chat") or {}
    sender = message.get("from") or message.get("from_user") or {}
    if not _is_group(chat):
        return False
    text = (message.get("text") or "").strip()
    if not text:
        return False
    chat_id = chat.get("id")
    normalized = _norm(text)
    alias_command = resolve_custom_alias(chat_id, text)
    if alias_command:
        normalized = {
            "ban": "بن",
            "unban": "آنبن",
            "mute": "سکوت",
            "unmute": "رفع سکوت",
        }[alias_command]
    uid = sender.get("id")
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
    is_unban = normalized in ("آنبن", "آن‌بن", "رفع بن", "unban", "/unban")
    is_kick = normalized in ("اخراج", "اخراج کن", "بنداز بیرون", "kick", "/kick")
    is_unmute = normalized in ("رفع سکوت", "آزاد", "آزادش کن", "unmute")
    is_warn = normalized == "اخطار" or normalized.startswith("اخطار ")
    is_warnings = normalized in ("اخطارها", "پرونده اخطار")
    is_clear_warnings = normalized in ("پاک کردن اخطار", "حذف اخطارها", "پاکسازی اخطار")
    is_security_report = normalized in ("گزارش امنیتی", "گزارش امنیتی گروه", "آمار امنیتی", "گزارش تخلفات")
    is_auto_strikes_status = normalized in ("وضعیت اخطار خودکار", "تنظیم اخطار خودکار")
    is_auto_strikes_on = normalized in ("اخطار خودکار روشن", "فعال سازی اخطار خودکار", "فعال‌سازی اخطار خودکار", "روشن کردن اخطار خودکار")
    is_auto_strikes_off = normalized in ("اخطار خودکار خاموش", "غیرفعال سازی اخطار خودکار", "غیرفعال‌سازی اخطار خودکار", "خاموش کردن اخطار خودکار")
    if not (is_link_request or is_mute or is_ban or is_unban or is_kick or is_unmute or is_warn or is_warnings or is_clear_warnings or is_security_report or is_auto_strikes_status or is_auto_strikes_on or is_auto_strikes_off):
        return False
    # Group trial is per chat, not per member; ordinary chat messages are not blocked.
    if not _group_trial(bot, chat, sender):
        return True

    actor_admin = _admin(bot, chat_id, uid)
    if actor_admin is not True:
        _say(bot, chat_id, "⛔ این فرمان فقط برای مدیران تأییدشده همین گروه فعال است. اگر سامانه بله نتواند نقش مدیریتی را تأیید کند، برای جلوگیری از اقدام اشتباه فرمان اجرا نخواهد شد.")
        return True

    if is_security_report:
        try:
            _say(bot, chat_id, _security_report_text(chat_id))
        except Exception:
            _LOGGER.exception("Security report failed (chat_id=%s)", chat_id)
            _say(bot, chat_id, "⚠️ گزارش امنیتی فعلاً آماده نشد؛ کمی بعد دوباره تلاش کنید.")
        return True

    if is_auto_strikes_status:
        _say(bot, chat_id, _auto_moderation_setting_text(chat_id))
        return True
    if is_auto_strikes_on or is_auto_strikes_off:
        from database import get_group_settings, set_group_settings
        settings = get_group_settings(chat_id)
        settings["mg_auto_moderation_strikes"] = bool(is_auto_strikes_on)
        set_group_settings(chat_id, settings)
        _say(bot, chat_id, _auto_moderation_setting_text(chat_id))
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
        _say(bot, chat_id, "⚠️ امکان تأیید وضعیت مدیریتی این عضو از طریق سامانه بله فراهم نشد؛ برای جلوگیری از اقدام اشتباه، عملیات متوقف شد.")
        return True
    if target_admin is True:
        _say(bot, chat_id, "⛔ برای حفاظت از مدیران، این فرمان روی مدیر یا مالک گروه اجرا نمی‌شود.")
        return True

    if is_warn:
        return _warning_command(bot, chat, sender, target_id, target, "add", normalized[len("اخطار"):].strip())
    if is_warnings:
        return _warning_command(bot, chat, sender, target_id, target, "show")
    if is_clear_warnings:
        return _warning_command(bot, chat, sender, target_id, target, "clear")

    target_name = html.escape(str(target.get("first_name") or target.get("username") or target_id)[:80])
    reference = uuid.uuid4().hex[:12].upper()
    action_title = None
    action_text = None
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
            action_title = "اعمال محدودیت سکوت"
            action_text = f"محدودیت ارسال پیام به مدت {duration}"
        elif is_ban:
            bot.ban_chat_member(chat_id, target_id)
            action_title = "مسدودسازی عضو"
            action_text = "مسدودسازی عضو"
        elif is_unban:
            bot.unban_chat_member(chat_id, target_id, only_if_banned=True)
            action_title = "رفع مسدودیت عضو"
            action_text = "برداشتن مسدودیت"
        elif is_kick:
            bot.ban_chat_member(chat_id, target_id)
            try:
                bot.unban_chat_member(chat_id, target_id, only_if_banned=True)
                action_title = "اخراج عضو"
                action_text = "اخراج از گروه و بازکردن امکان ورود مجدد"
            except Exception:
                _LOGGER.exception("Kick partially completed; unban failed (reference=%s)", reference)
                _security_notice(
                    bot, chat, "اخراج ناقص عضو", member=target,
                    reason="درخواست مدیر گروه", action="اخراج انجام شد؛ رفع مسدودیت خودکار تأیید نشد",
                    outcome="وضعیت مسدودیت را مدیر گروه بررسی کند.",
                    operator=sender, reference=reference,
                )
                return True
        elif is_unmute:
            keyboard = {"inline_keyboard": [[
                {"text": "✅ بله، لغو سکوت", "callback_data": f"mgunmute:confirm:{target_id}:{uid}"},
                {"text": "❌ خیر، انصراف", "callback_data": f"mgunmute:cancel:{target_id}:{uid}"},
            ]]}
            bot.send_message(
                chat_id,
                f"『 MASIH GUARD 』\n⚠️ <b>{target_name}</b> عزیز، آیا از لغو سکوت اطمینان دارید؟",
                parse_mode="HTML", reply_markup=keyboard,
            )
            return True
    except Exception as exc:
        _LOGGER.exception(
            "Group moderation API operation failed (action=%s, chat_id=%s, target_id=%s, reference=%s)",
            "mute" if is_mute else "ban" if is_ban else "unban" if is_unban else "kick" if is_kick else "unmute",
            chat_id, target_id, reference,
        )
        try:
            _security_notice(
                bot, chat, "عملیات مدیریتی ناموفق", member=target,
                reason=f"خطای API بله: {type(exc).__name__}",
                action="عملیات اجرا نشد",
                outcome="اجرای عملیات از سوی API تأیید نشد؛ گزارش فنی در لاگ سرور ثبت شد.",
                operator=sender, reference=reference,
            )
        except Exception:
            _LOGGER.exception("Could not send moderation failure notice (reference=%s)", reference)
        return True

    # Reporting is deliberately outside the API-operation try block: a report
    # delivery failure must never turn a successful moderation action into a false failure.
    try:
        if action_title == "مسدودسازی عضو":
            report = (
                "🚫 <b>گزارش مسدودسازی!</b>\n"
                f"👤 کاربر <b>{target_name}</b> (uid:<code>{html.escape(target_id)}</code>) مسدود شد.\n"
                "『 MASIH HACKRING 』"
            )
            keyboard = {"inline_keyboard": [[
                {"text": "↩️ لغو مسدودسازی", "callback_data": f"mgban:undo:{target_id}:{uid}"}
            ]]}
            bot.send_message(chat_id, report, parse_mode="HTML", reply_markup=keyboard)
        else:
            outcome = (
                "محدودیت با موفقیت ثبت شد و پس از پایان زمان تعیین‌شده منقضی می‌شود."
                if is_mute else
                "مسدودیت با موفقیت برداشته شد." if is_unban else
                "عضو با موفقیت اخراج شد."
            )
            _security_notice(
                bot, chat, action_title, member=target,
                reason="درخواست مدیر گروه", action=action_text,
                outcome=outcome, operator=sender, reference=reference,
            )
    except Exception:
        _LOGGER.exception(
            "Moderation succeeded but confirmation report delivery failed (chat_id=%s, target_id=%s, reference=%s)",
            chat_id, target_id, reference,
        )
    return True

def is_group_admin(bot, chat_id, user_id):
    """Return True/False when Bale confirms the member role, otherwise None."""
    return _admin(bot, chat_id, user_id)

def handle_ban_callback(bot, callback):
    data = str(callback.get("data") or "")
    if not data.startswith("mgban:"):
        return False
    callback_id = callback.get("id") or callback.get("callback_id") or callback.get("callback_query_id")
    actor = callback.get("from") or callback.get("from_user") or {}
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    parts = data.split(":")
    if len(parts) != 4 or parts[1] != "undo" or chat.get("type") not in ("group", "supergroup"):
        if callback_id:
            try: bot.answer_callback(callback_id, "درخواست معتبر نیست.", show_alert=True)
            except Exception: pass
        return True
    _, _, target_id, requester_id = parts
    if str(actor.get("id")) != requester_id or _admin(bot, chat.get("id"), actor.get("id")) is not True:
        if callback_id:
            try: bot.answer_callback(callback_id, "فقط مدیر تأییدشده‌ای که این مسدودسازی را انجام داده مجاز است.", show_alert=True)
            except Exception: pass
        return True
    try:
        current = bot.get_chat_member(chat.get("id"), target_id) or {}
        status = str(current.get("status") or current.get("role") or "").casefold().split(".")[-1]
        if status not in ("kicked", "banned"):
            raise RuntimeError("Member is not banned")
        bot.unban_chat_member(chat.get("id"), target_id, only_if_banned=True)
        try:
            bot.edit_message_text(chat.get("id"), message.get("message_id"),
                "🚫 <b>گزارش مسدودسازی</b>\n✅ مسدودیت این کاربر با درخواست مدیر لغو شد.",
                parse_mode="HTML")
        except Exception:
            pass
        if callback_id:
            try: bot.answer_callback(callback_id, "مسدودسازی لغو شد.")
            except Exception: pass
    except Exception:
        if callback_id:
            try: bot.answer_callback(callback_id, "لغو مسدودسازی انجام نشد؛ وضعیت کاربر و دسترسی ربات را بررسی کنید.", show_alert=True)
            except Exception: pass
    return True


def handle_unmute_callback(bot, callback):
    data = str(callback.get("data") or "")
    if not data.startswith("mgunmute:"):
        return False
    callback_id = callback.get("id") or callback.get("callback_query_id")
    actor = callback.get("from") or callback.get("from_user") or {}
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    parts = data.split(":")
    if len(parts) != 4 or chat.get("type") not in ("group", "supergroup"):
        if callback_id: bot.answer_callback(callback_id, "درخواست معتبر نیست.", show_alert=True)
        return True
    _, action, target_id, requester_id = parts
    if str(actor.get("id")) != requester_id or _admin(bot, chat.get("id"), actor.get("id")) is not True:
        if callback_id: bot.answer_callback(callback_id, "فقط مدیر تأییدشده‌ای که درخواست را ساخته مجاز است.", show_alert=True)
        return True
    if action == "cancel":
        if callback_id: bot.answer_callback(callback_id, "درخواست لغو شد.")
        try:
            bot.edit_message_text(chat.get("id"), message.get("message_id"), "『 MASIH GUARD 』\n❎ درخواست لغو سکوت انجام نشد.")
        except Exception:
            pass
        return True
    if action != "confirm":
        if callback_id: bot.answer_callback(callback_id, "گزینه نامعتبر است.", show_alert=True)
        return True
    try:
        current = bot.get_chat_member(chat.get("id"), target_id) or {}
        if current.get("status") != "restricted":
            raise RuntimeError("Member is not currently restricted")
        chat_info = bot.get_chat(chat.get("id")) or {}
        defaults = chat_info.get("permissions") or {}
        permissions = {
            key: bool(defaults.get(key, True))
            for key in (
                "can_send_messages", "can_send_media_messages",
                "can_send_other_messages", "can_add_web_page_previews",
                "can_send_polls", "can_invite_users", "can_pin_messages",
                "can_change_info",
            )
        }
        bot.restrict_chat_member(chat.get("id"), target_id, permissions)
        try:
            bot.edit_message_text(chat.get("id"), message.get("message_id"),
                "『 MASIH GUARD 』\n✅ محدودیت سکوت با تأیید مدیر برداشته شد.")
        except Exception:
            pass
        if callback_id: bot.answer_callback(callback_id, "سکوت با موفقیت لغو شد.")
    except Exception:
        if callback_id:
            try: bot.answer_callback(callback_id, "لغو سکوت انجام نشد؛ وضعیت عضو و دسترسی ربات را بررسی کنید.", show_alert=True)
            except Exception: pass
    return True


def handle_muted_member_attempt(bot, message):
    chat = message.get("chat") or {}
    sender = message.get("from") or message.get("from_user") or {}
    if chat.get("type") not in ("group", "supergroup") or not sender.get("id"):
        return False
    try:
        member = bot.get_chat_member(chat.get("id"), sender.get("id")) or {}
    except Exception:
        return False
    if member.get("status") != "restricted" or member.get("can_send_messages") is not False:
        return False
    mid = message.get("message_id")
    try:
        if mid is not None:
            bot.delete_message(chat.get("id"), mid)
    except Exception:
        pass
    name = html.escape(str(sender.get("first_name") or sender.get("username") or "کاربر")[:80])
    uid = html.escape(str(sender.get("id")))
    _say(bot, chat.get("id"),
        "『 <b>MASIH GUARD</b> 』\n"
        "⛔ <b>محدودیت ارسال پیام فعال است</b>\n"
        f"👤 عضو: <b>{name}</b>\n"
        f"🆔 شناسه: <code>{uid}</code>\n"
        "📌 تا پایان زمان سکوت، ارسال پیام مجاز نیست.\n"
        "『 MASIH HACKRING 』")
    return True

