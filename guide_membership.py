"""Mandatory, live-verified guide-channel membership gate for group admins."""
import logging
import os

log = logging.getLogger("masih-guard-subscription")

GUIDE_CHANNEL = "@masih_coder"
GUIDE_CHANNEL_URL = "https://ble.ir/masih_coder"
CALLBACK_PREFIX = "mgjoin:"
# Temporary switch: re-enable later by setting GUIDE_MEMBERSHIP_ENABLED=1.
GUIDE_MEMBERSHIP_ENABLED = os.getenv("GUIDE_MEMBERSHIP_ENABLED", "0").strip().casefold() in {"1", "true", "yes", "on"}


def _member_status(member):
    """Normalize documented Bale member response variants; unknown states fail closed."""
    if not isinstance(member, dict):
        return False
    for key in ("result", "data", "member", "chat_member"):
        nested = member.get(key)
        if isinstance(nested, dict) and _member_status(nested):
            return True
    raw_status = (
        member.get("status") or member.get("role") or member.get("member_status")
        or member.get("chat_member_status") or ""
    )
    status = str(raw_status).strip().casefold().replace("-", "_").replace(" ", "_")
    if status in {"member", "administrator", "admin", "creator", "owner", "chat_owner", "chat_admin"}:
        return True
    if status in {"restricted", "restricted_member"}:
        return member.get("is_member") is True
    return False


def check_guide_membership(bot, user_id):
    """Return success only when Bale confirms the user's current channel membership."""
    if user_id is None:
        return False, "unknown"
    try:
        member = bot.get_chat_member(GUIDE_CHANNEL, user_id)
    except Exception:
        log.exception("Guide channel membership lookup failed")
        return False, "unavailable"
    joined = _member_status(member)
    if not joined and isinstance(member, dict):
        log.warning(
            "Guide membership not confirmed; response keys=%s status=%r role=%r",
            sorted(member.keys()), member.get("status"), member.get("role"),
        )
    return (joined, "joined" if joined else "not_joined")


def _keyboard():
    return {
        "inline_keyboard": [
            [{"text": "📢 عضویت در کانال راهنما", "url": GUIDE_CHANNEL_URL}],
            [{"text": "✅ عضو شدم؛ بررسی کن", "callback_data": CALLBACK_PREFIX + "check"}],
            [{"text": "🎛 پنل", "callback_data": CALLBACK_PREFIX + "panel"}],
        ]
    }


def send_join_prompt(bot, chat_id, user_id=None, state="not_joined"):
    text = (
        "🔐 <b>دسترسی محدود</b>\n\n"
        "• مدیر گرامی، برای استفاده از دستورات مدیریتی مسیح گارد، "
        "عضویت در کانال راهنما الزامی است.\n\n"
        "›› ابتدا عضو کانال شوید و سپس «عضو شدم؛ بررسی کن» را بزنید.\n"
        "🤖 ربات باید در کانال راهنما امکان بررسی اعضا را داشته باشد؛ "
        "در صورت خطای بررسی، مالک باید دسترسی ربات به کانال را بررسی کند."
    )
    if state == "unavailable":
        text += "\n\n⚠️ سرویس بله فعلاً عضویت را تأیید نکرد؛ دسترسی مدیریتی تا بررسی واقعی بسته می‌ماند."
    return bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=_keyboard())


def require_guide_membership(bot, chat_id, user_id):
    if not GUIDE_MEMBERSHIP_ENABLED:
        return True
    joined, state = check_guide_membership(bot, user_id)
    if joined:
        return True
    send_join_prompt(bot, chat_id, user_id, state=state)
    return False


def handle_join_callback(bot, callback, is_group_admin, open_panel=None):
    data = str(callback.get("data") or "")
    if not data.startswith(CALLBACK_PREFIX):
        return False
    if not GUIDE_MEMBERSHIP_ENABLED:
        callback_id = callback.get("id") or callback.get("callback_id") or callback.get("callback_query_id")
        if callback_id:
            try:
                bot.answer_callback(callback_id, "عضویت اجباری فعلاً غیرفعال است.", show_alert=False)
            except Exception:
                log.exception("Could not answer disabled guide membership callback")
        return True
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
        answer("این عملیات فقط برای مدیر یا مالک تأییدشده همین گروه امکان‌پذیر است.")
        return True

    action = data[len(CALLBACK_PREFIX):]
    if action not in {"check", "panel"}:
        answer("درخواست معتبر نیست.")
        return True

    joined, state = check_guide_membership(bot, user_id)
    if not joined:
        answer(
            "عضویت در کانال هنوز تأیید نشده است." if state == "not_joined"
            else "بررسی عضویت از سمت بله ناموفق بود؛ دسترسی بسته باقی ماند.",
            alert=True,
        )
        try:
            bot.edit_message_text(
                chat_id, message_id,
                "🔐 <b>عضویت هنوز تأیید نشد.</b>\n"
                "ابتدا عضو کانال راهنما شوید و دوباره دکمه بررسی را بزنید.\n"
                "اگر عضو هستید، مالک ربات باید دسترسی بررسی اعضای کانال را برای ربات فعال کند.",
                parse_mode="HTML", reply_markup=_keyboard(),
            )
        except Exception:
            log.exception("Could not refresh guide membership prompt")
        return True

    try:
        bot.edit_message_text(
            chat_id, message_id,
            "🎉 <b>عضویت شما با موفقیت تأیید شد!</b>\n\n"
            "✅ عضویت فعلی شما در کانال راهنما توسط بله بررسی شد.\n"
            "اکنون دستور مدیریتی موردنظر را دوباره ارسال کنید.\n\n"
            "『 MASIH HACKRING 』",
            parse_mode="HTML",
        )
    except Exception:
        log.exception("Could not edit guide membership prompt after successful verification")
        try:
            bot.send_message(chat_id, "🎉 عضویت شما تأیید شد؛ اکنون دستور موردنظر را دوباره ارسال کنید.")
        except Exception:
            log.exception("Could not send guide membership success notice")
    answer("عضویت شما با موفقیت تأیید شد.", alert=False)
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
