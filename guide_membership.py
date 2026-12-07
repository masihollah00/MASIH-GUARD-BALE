"""Mandatory channel membership gate for group-management commands."""
import logging

from database import connect

log = logging.getLogger("masih-guard-subscription")

GUIDE_CHANNEL = "@masih_coder"
GUIDE_CHANNEL_URL = "https://ble.ir/masih_coder"
CALLBACK_PREFIX = "mgjoin:"


def _member_status(member):
    """Normalize Bale getChatMember response variants without guessing membership."""
    if not isinstance(member, dict):
        return False
    for key in ("result", "data", "member", "chat_member"):
        nested = member.get(key)
        if isinstance(nested, dict) and _member_status(nested):
            return True
    raw_status = member.get("status") or member.get("role") or member.get("member_status") or member.get("chat_member_status") or ""
    status = str(raw_status).strip().casefold().replace("-", "_").replace(" ", "_")
    if status in {"member", "administrator", "admin", "creator", "owner", "chat_owner", "chat_admin", "active", "is_member"}:
        return True
    if status in {"restricted", "restricted_member"}:
        return member.get("is_member") is True
    return False


def check_guide_membership(bot, user_id):
    """Return (True, 'joined') only for a confirmed current channel member.

    API errors and unknown response shapes deliberately fail closed.
    """
    if user_id is None:
        return False, "unknown"
    try:
        member = bot.get_chat_member(GUIDE_CHANNEL, user_id)
    except Exception:
        log.exception("Guide channel membership lookup failed")
        return False, "unavailable"
    joined = _member_status(member)
    if not joined and isinstance(member, dict):
        log.warning("Guide membership not confirmed; response keys=%s status=%r role=%r", sorted(member.keys()), member.get("status"), member.get("role"))
    return (joined, "joined" if joined else "not_joined")


def _keyboard():
    return {
        "inline_keyboard": [
            [{"text": "📢 عضویت در کانال راهنما", "url": GUIDE_CHANNEL_URL}],
            [{"text": "✅ عضو شدم؛ بررسی کن", "callback_data": CALLBACK_PREFIX + "check"}],
            [{"text": "🎛 پنل", "callback_data": CALLBACK_PREFIX + "panel"}],
        ]
    }


def send_join_prompt(bot, chat_id, user_id=None):
    text = (
        "🔐 <b>دسترسی محدود</b>\n\n"
        "• مدیر گرامی، برای استفاده از دستورات مدیریتی مسیح گارد، "
        "عضویت شما در کانال راهنمای ربات الزامی است.\n\n"
        "›› ابتدا عضو کانال شوید و سپس «عضو شدم؛ بررسی کن» را بزنید. "
        "فعال‌سازی برای مدیر تأییدشده همین گروه ثبت می‌شود. ✨\\n"
        "نکته: به‌دلیل محدودیت بررسی عضویت بله، این مرحله بر پایه اعلام شماست و عضویت کانال را مستقلاً تأیید نمی‌کند."
    )
    return bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=_keyboard())


def _is_approved(user_id):
    if user_id is None:
        return False
    with connect() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS guide_membership_approvals (user_id TEXT PRIMARY KEY, approved_at TEXT NOT NULL)"
        )
        row = db.execute(
            "SELECT 1 FROM guide_membership_approvals WHERE user_id = ?",
            (str(user_id),),
        ).fetchone()
    return row is not None


def _approve(user_id):
    from datetime import datetime, timezone
    with connect() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS guide_membership_approvals (user_id TEXT PRIMARY KEY, approved_at TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO guide_membership_approvals(user_id, approved_at) VALUES(?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET approved_at=excluded.approved_at",
            (str(user_id), datetime.now(timezone.utc).isoformat()),
        )


def require_guide_membership(bot, chat_id, user_id):
    if _is_approved(user_id):
        return True
    joined, state = check_guide_membership(bot, user_id)
    if joined:
        return True
    send_join_prompt(bot, chat_id, user_id)
    if state == "unavailable":
        try:
            bot.send_message(
                chat_id,
                "⚠️ بررسی عضویت فعلاً از سمت بله پاسخ معتبر نگرفت. "
                "دسترسی بسته باقی ماند؛ مدیر ربات باید مدیر کانال راهنما باشد و دوباره تلاش کنید."
            )
        except Exception:
            log.exception("Could not send membership lookup failure notice")
    return False


def handle_join_callback(bot, callback, is_group_admin, open_panel=None):
    data = str(callback.get("data") or "")
    if not data.startswith(CALLBACK_PREFIX):
        return False
    callback_id = callback.get("id") or callback.get("callback_id") or callback.get("callback_query_id")
    actor = callback.get("from") or callback.get("from_user") or callback.get("user") or {}
    user_id = actor.get("id")
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    message_id = message.get("message_id")

    def answer(value, alert=True):
        if callback_id:
            try:
                bot.answer_callback(callback_id, value, show_alert=alert)
            except Exception:
                log.exception("Could not answer guide membership callback")

    if user_id is None or chat_id is None or message_id is None:
        answer("اطلاعات درخواست کامل نیست؛ دوباره از پیام عضویت اقدام کنید.")
        return True
    if chat.get("type") not in {"group", "supergroup"} or is_group_admin(bot, chat_id, user_id) is not True:
        answer("فعال‌سازی فقط برای مدیر یا مالک تأییدشده همین گروه امکان‌پذیر است.")
        return True

    action = data[len(CALLBACK_PREFIX):]
    if action not in {"check", "panel"}:
        answer("درخواست معتبر نیست.")
        return True
    # Explicit self-attestation after the user has joined the guide channel.
    # Persist the approval for this confirmed group admin; this is self-attestation, not API verification.
    try:
        _approve(user_id)
    except Exception:
        log.exception("Could not persist guide membership self-attestation")
        answer("فعلاً ذخیره‌سازی فعال‌سازی انجام نشد؛ دوباره تلاش کنید.")
        return True

    try:
        bot.edit_message_text(
            chat_id,
            message_id,
            "🎉 <b>عضویت شما فعال شد!</b>\n\n"
            "✅ دسترسی دستورات مدیریتی برای حساب شما تأیید شد.\n"
            "اکنون دستور موردنظر را دوباره ارسال کنید.\n\n"
            "『 MASIH HACKRING 』",
            parse_mode="HTML",
        )
    except Exception:
        log.exception("Could not edit guide membership prompt after successful check")
        try:
            bot.send_message(
                chat_id,
                "🎉 عضویت شما فعال شد! اکنون دستور موردنظر را دوباره ارسال کنید."
            )
        except Exception:
            log.exception("Could not send guide membership success notice")
    answer("عضویت شما فعال شد.", alert=False)
    if action == "panel" and callable(open_panel):
        try:
            open_panel(bot, chat_id, user_id, chat=chat, sender=actor)
        except Exception:
            log.exception("Could not open panel after successful guide membership check")
            try:
                bot.send_message(chat_id, "عضویت تأیید شد؛ برای باز کردن پنل، دوباره «پنل» را ارسال کنید.")
            except Exception:
                log.exception("Could not send panel fallback after guide membership check")
    return True
