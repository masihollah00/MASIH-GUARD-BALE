"""Group owner control center: backups, audit trail and admin summaries."""
import html
import json
import logging
from datetime import datetime, timedelta, timezone

from config import OWNER_ID, OWNER_USERNAME
from database import connect, get_group_settings, set_group_settings, log_action
from moderation_service import is_group_admin

log = logging.getLogger("masih-guard-admin-center")
GROUP_TYPES = ("group", "supergroup")
BACKUP_PREFIX = "MASIH_GUARD_BACKUP_V1\n"


def _send(bot, chat_id, text):
    return bot.send_message(chat_id, text)


def _is_owner(actor):
    username = str(actor.get("username") or actor.get("user_name") or "").lstrip("@").casefold()
    return bool((OWNER_ID and str(actor.get("id")) == str(OWNER_ID)) or
                (OWNER_USERNAME and username == OWNER_USERNAME))


def _backup(chat_id, title):
    settings = get_group_settings(chat_id)
    payload = {
        "schema": 1,
        "chat_id": str(chat_id),
        "title": str(title or ""),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "settings": settings if isinstance(settings, dict) else {},
    }
    return BACKUP_PREFIX + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _restore(chat_id, raw):
    raw = str(raw or "").strip()
    if raw.startswith(BACKUP_PREFIX):
        raw = raw[len(BACKUP_PREFIX):]
    elif raw.startswith("MASIH_GUARD_BACKUP_V1"):
        raw = raw.split("\n", 1)[-1]
    if len(raw.encode("utf-8")) > 12000:
        raise ValueError("backup too large")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError("unsupported backup schema")
    if str(data.get("chat_id")) != str(chat_id):
        raise ValueError("backup belongs to another group")
    settings = data.get("settings")
    if not isinstance(settings, dict):
        raise ValueError("invalid settings")
    # Refuse unknown root structures and restore only the settings object.
    set_group_settings(chat_id, settings)
    return len(settings)


def _group_summary(chat_id, title):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    with connect() as db:
        members = db.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(message_count),0) AS total, "
            "SUM(CASE WHEN last_seen>=? THEN 1 ELSE 0 END) AS active "
            "FROM mg_group_members WHERE chat_id=?", (cutoff, str(chat_id))
        ).fetchone()
        top = db.execute(
            "SELECT first_name,username,message_count FROM mg_group_members "
            "WHERE chat_id=? ORDER BY message_count DESC,last_seen DESC LIMIT 3",
            (str(chat_id),)
        ).fetchall()
    settings = get_group_settings(chat_id)
    enabled = [key for key, value in settings.items()
               if (key.endswith("_enabled") or key.startswith("lock_")) and value is True]
    top_lines = [
        f"• {html.escape(str(row['first_name'] or row['username'] or 'عضو'))}: "
        f"{int(row['message_count'] or 0)} پیام | لول {int(row['message_count'] or 0) // 30}"
        for row in top
    ] or ["• هنوز داده کافی ثبت نشده است."]
    return (
        "🧠 <b>خلاصه مدیریتی گروه</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👥 گروه: <b>{html.escape(str(title or 'گروه'))}</b>\n"
        f"👤 اعضای مشاهده‌شده: <b>{int(members['n'] or 0)}</b>\n"
        f"🟢 فعال در ۷ روز اخیر: <b>{int(members['active'] or 0)}</b>\n"
        f"💬 پیام‌های معتبر ثبت‌شده: <b>{int(members['total'] or 0)}</b>\n"
        f"🛡️ تنظیمات امنیتی روشنِ قابل‌شناسایی: <b>{len(enabled)}</b>\n\n"
        "<b>سه عضو فعال‌تر</b>\n" + "\n".join(top_lines) +
        "\n\nℹ️ این خلاصه از داده‌های واقعی دریافت‌شده توسط ربات ساخته شده و اعضای مشاهده‌نشده را حدس نمی‌زند."
    )


def _group_ai_context(chat_id, title):
    """Build a privacy-preserving prompt from aggregates only; never reads raw chat messages."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    with connect() as db:
        members = db.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(message_count),0) AS total, "
            "SUM(CASE WHEN last_seen>=? THEN 1 ELSE 0 END) AS active "
            "FROM mg_group_members WHERE chat_id=?", (cutoff, str(chat_id))
        ).fetchone()
        top = db.execute(
            "SELECT first_name,username,message_count FROM mg_group_members "
            "WHERE chat_id=? ORDER BY message_count DESC,last_seen DESC LIMIT 5",
            (str(chat_id),)
        ).fetchall()
        events = db.execute(
            "SELECT action,COUNT(*) AS n FROM audit_logs WHERE detail LIKE ? "
            "AND created_at>=? GROUP BY action ORDER BY n DESC LIMIT 8",
            (f"%chat_id={str(chat_id)};%", cutoff)
        ).fetchall()
    top_text = "\n".join(
        f"- {str(row['first_name'] or row['username'] or 'عضو')}: {int(row['message_count'] or 0)} پیام، لول {int(row['message_count'] or 0)//30}"
        for row in top
    ) or "- داده کافی ثبت نشده"
    event_text = "\n".join(f"- {row['action']}: {int(row['n'])}" for row in events) or "- رویداد مدیریتی ثبت نشده"
    return (
        "به عنوان دستیار مدیریتی فارسی، فقط بر اساس داده‌های ساختاریافته زیر یک تحلیل کوتاه و کاربردی ارائه کن. "
        "روندها را از داده‌های موجود جدا کن، عدم قطعیت را بگو و توصیه‌های عملی کم‌خطر بده. "
        "هیچ واقعیتی درباره محتوای گفتگو، نیت اعضا یا تخلفی که در داده نیست حدس نزن. "
        "این داده‌ها آمار فعالیت و گزارش رویدادها هستند؛ متن پیام‌های اعضا جمع‌آوری یا ارسال نشده است.\n\n"
        f"گروه: {title}\n"
        f"اعضای ثبت‌شده: {int(members['n'] or 0)}\n"
        f"فعال در هفت روز اخیر: {int(members['active'] or 0)}\n"
        f"پیام‌های معتبر ثبت‌شده: {int(members['total'] or 0)}\n"
        f"اعضای پرتلاش:\n{top_text}\n"
        f"رویدادهای مدیریتی هفت روز اخیر:\n{event_text}"
    )


def _audit_text(chat_id):
    with connect() as db:
        rows = db.execute(
            "SELECT actor_id,action,detail,created_at FROM audit_logs "
            "WHERE detail LIKE ? ORDER BY id DESC LIMIT 15",
            (f"%chat_id={str(chat_id)};%",)
        ).fetchall()
    if not rows:
        return "📜 هنوز رویداد مدیریتی ثبت‌شده‌ای برای این گروه پیدا نشد."
    lines = ["📜 <b>آخرین رویدادهای مدیریتی گروه</b>", "━━━━━━━━━━━━━━━━━━"]
    for row in rows:
        stamp = str(row["created_at"] or "").replace("T", " ")[:16]
        lines.append(
            f"• {html.escape(str(row['action']))} | مدیر <code>{html.escape(str(row['actor_id']))}</code> "
            f"| {html.escape(stamp)}"
        )
    return "\n".join(lines)


def _groups_text():
    with connect() as db:
        rows = db.execute(
            "SELECT chat_id,title,owner_id,access_until,trial_ends_at FROM groups ORDER BY title COLLATE NOCASE LIMIT 50"
        ).fetchall()
    if not rows:
        return "هنوز گروهی ثبت نشده است. با افزودن ربات به گروه و دریافت اولین پیام، گروه ثبت می‌شود."
    lines = ["🗂️ <b>مرکز گروه‌های ثبت‌شده</b>", "━━━━━━━━━━━━━━━━━━"]
    for row in rows:
        until = row["access_until"] or row["trial_ends_at"] or "ثبت‌نشده"
        lines.append(
            f"• <b>{html.escape(str(row['title'] or 'گروه بدون نام'))}</b> "
            f"| شناسه <code>{html.escape(str(row['chat_id']))}</code> "
            f"| اعتبار: {html.escape(str(until)[:10])}"
        )
    lines.append("\nحداکثر ۵۰ گروه نخست نمایش داده می‌شود.")
    return "\n".join(lines)


def handle_admin_center_message(bot, message, ai_callback=None):
    chat = message.get("chat") or {}
    actor = message.get("from") or message.get("from_user") or {}
    uid = actor.get("id")
    text = str(message.get("text") or "").strip()
    normalized = text.replace("ي", "ی").replace("ك", "ک")
    chat_id = chat.get("id")
    if chat.get("type") == "private" and normalized in {"مرکز گروه‌ها", "گروه‌های من"}:
        if not _is_owner(actor):
            _send(bot, chat_id, "⛔ دسترسی به این بخش به مالک اصلی سامانه محدود شده است.")
            return True
        _send(bot, chat_id, _groups_text())
        log_action(uid, "multi_group_center", "owner opened registered group list")
        return True
    if chat.get("type") not in GROUP_TYPES:
        return False
    commands = {"پشتیبان گروه", "بازیابی تنظیمات", "گزارش رویدادهای گروه", "تحلیل مدیریتی گروه", "تحلیل هوشمند گروه"}
    if normalized not in commands:
        return False
    if uid is None or is_group_admin(bot, chat_id, uid) is not True:
        _send(bot, chat_id, "⛔ استفاده از این ابزار فقط برای مالک یا مدیر تأییدشده همین گروه مجاز است.")
        return True
    detail = f"chat_id={chat_id}; command={normalized}"
    if normalized == "پشتیبان گروه":
        payload = _backup(chat_id, chat.get("title"))
        _send(bot, chat_id, payload)
        log_action(uid, "group_backup_created", detail)
    elif normalized == "بازیابی تنظیمات":
        reply = message.get("reply_to_message") or message.get("reply_to") or {}
        raw = reply.get("text") or reply.get("caption") or ""
        try:
            restored = _restore(chat_id, raw)
        except (ValueError, TypeError, json.JSONDecodeError):
            _send(bot, chat_id, "⚠️ نسخه پشتیبان قابل تأیید نیست. لطفاً به پیام کامل «پشتیبان گروه» که در همین گروه ایجاد شده است پاسخ دهید.")
            return True
        _send(bot, chat_id, f"✅ <b>بازیابی تنظیمات با موفقیت انجام شد.</b>\nتعداد بخش‌های بازگردانی‌شده: <b>{restored}</b>")
        log_action(uid, "group_backup_restored", detail)
    elif normalized == "گزارش رویدادهای گروه":
        _send(bot, chat_id, _audit_text(chat_id))
        log_action(uid, "group_audit_viewed", detail)
    elif normalized == "تحلیل هوشمند گروه":
        prompt = _group_ai_context(chat_id, chat.get("title"))
        if callable(ai_callback):
            _send(bot, chat_id, ai_callback(prompt))
        else:
            _send(bot, chat_id, _group_summary(chat_id, chat.get("title")))
        log_action(uid, "group_ai_summary", detail)
    else:
        _send(bot, chat_id, _group_summary(chat_id, chat.get("title")))
        log_action(uid, "group_ai_summary", detail)
    return True
