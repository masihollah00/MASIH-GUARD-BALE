"""Group owner control center: backups, audit trail and admin summaries."""
import html
import json
import logging
import os
from datetime import datetime, timedelta, timezone

from config import OWNER_ID, OWNER_USERNAME
from database import connect, get_group_settings, set_group_settings, log_action
from moderation_service import is_group_admin
from database_transfer_service import create_database_snapshot, restore_database_snapshot_bytes
from incident_service import recent_incidents, record_incident

log = logging.getLogger("masih-guard-admin-center")
GROUP_TYPES = ("group", "supergroup")
BACKUP_PREFIX = "MASIH_GUARD_BACKUP_V1\n"


def _send(bot, chat_id, text, **kwargs):
    return bot.send_message(chat_id, text, **kwargs)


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


def _settings_history_text(chat_id):
    """Show only settings changes explicitly audited for this group."""
    with connect() as db:
        rows = db.execute(
            "SELECT actor_id,detail,created_at FROM audit_logs "
            "WHERE action='group_setting_changed' AND detail LIKE ? "
            "ORDER BY id DESC LIMIT 20",
            (f"%chat_id={str(chat_id)};%",)
        ).fetchall()
    if not rows:
        return "🧾 <b>تاریخچه تنظیمات گروه</b>\n━━━━━━━━━━━━━━━━━━\nهنوز تغییری در تنظیمات این گروه ثبت نشده است."
    labels = {
        "welcome_enabled": "خوشامدگویی",
        "weekly_challenge_enabled": "چالش هفتگی",
    }
    try:
        from moderation_rules import RULES
    except Exception:
        RULES = {}
    lines = ["🧾 <b>تاریخچه تغییرات تنظیمات گروه</b>", "━━━━━━━━━━━━━━━━━━"]
    for row in rows:
        detail = str(row["detail"] or "")
        fields = {}
        for part in detail.split(";"):
            if "=" in part:
                key, value = part.split("=", 1)
                fields[key.strip()] = value.strip()
        key = fields.get("key", "تنظیم نامشخص")
        filter_key = key.removeprefix("moderation_filters.")
        name = labels.get(key, "فیلتر: " + RULES.get(filter_key, {}).get("label", filter_key)
                           if key.startswith("moderation_filters.") else key)
        old_value = "روشن" if fields.get("old") == "1" else "خاموش"
        new_value = "روشن" if fields.get("new") == "1" else "خاموش"
        stamp = str(row["created_at"] or "").replace("T", " ")[:16]
        lines.append(
            f"• <b>{html.escape(name)}</b>: {old_value} ← {new_value}\n"
            f"مدیر: <code>{html.escape(str(row['actor_id']))}</code> | {html.escape(stamp)}"
        )
    lines.append("\nحداکثر ۲۰ تغییر اخیر نمایش داده می‌شود.")
    return "\n".join(lines)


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


def _bot_permissions_text(bot, chat_id):
    """Report only permissions explicitly returned by Bale for this bot."""
    try:
        me = bot.get_me() or {}
        bot_id = me.get("id")
        if bot_id is None:
            return "⚠️ شناسه ربات از سرویس بله دریافت نشد؛ وضعیت مجوزها قابل تأیید نیست."
        member = bot.get_chat_member(chat_id, bot_id) or {}
    except Exception as exc:
        log.warning("Bot permission check failed (%s)", type(exc).__name__)
        return "⚠️ دریافت وضعیت مجوزها از بله ناموفق بود. دسترسی API و وضعیت ربات را بررسی کنید."
    status = str(member.get("status") or member.get("role") or "نامشخص").casefold()
    labels = (
        ("can_delete_messages", "حذف پیام"),
        ("can_restrict_members", "محدودسازی اعضا"),
        ("can_invite_users", "دعوت اعضا"),
        ("can_pin_messages", "سنجاق پیام"),
        ("can_change_info", "تغییر اطلاعات گروه"),
        ("can_manage_chat", "مدیریت گروه"),
    )
    lines = ["🔎 <b>گزارش مجوزهای MASIH GUARD</b>", "━━━━━━━━━━━━━━━━━━",
             f"وضعیت ربات: <b>{html.escape(status)}</b>"]
    for key, title in labels:
        if key in member:
            value = bool(member.get(key))
            lines.append(f"{'✅' if value else '❌'} {title}: {'مجاز' if value else 'غیرفعال'}")
    if status not in {"administrator", "admin", "creator", "owner"}:
        lines.append("⚠️ ربات مدیر گروه نیست؛ برای اجرای ابزارهای مدیریتی، آن را مدیر کنید.")
    elif not any(key in member for key, _ in labels):
        lines.append("ℹ️ بله جزئیات مجوزهای مدیریتی را در پاسخ خود ارائه نکرد.")
    lines.append("\nاین گزارش فقط بر اساس اطلاعاتی است که API بله در همین لحظه برگردانده است.")
    return "\n".join(lines)


def _group_security_assessment(chat_id):
    """Assess configured protections only; never infer incidents from missing data."""
    from moderation_rules import RULES, enabled_flags

    settings = get_group_settings(chat_id)
    flags = enabled_flags(settings)
    critical = ("link", "ads", "flood", "invite", "scam", "phishing",
                "fake_support", "fake_identity", "files")
    disabled = [key for key in critical if key in RULES and not flags.get(key, True)]
    enabled_count = sum(1 for key in RULES if flags.get(key, True))
    total = len(RULES)
    lines = [
        "🛡️ <b>ارزیابی محافظ‌های امنیتی</b>",
        f"محافظ‌های فعال: <b>{enabled_count} از {total}</b>",
    ]
    if disabled:
        names = "، ".join(RULES[key]["label"] for key in disabled)
        lines.extend([
            f"⚠️ محافظ‌های مهم خاموش: <b>{len(disabled)}</b>",
            html.escape(names),
            "پیشنهاد: اگر خاموشی عمدی نیست، این محافظ‌ها را از پنل دوباره فعال کنید.",
        ])
        level = "نیازمند بازبینی"
    else:
        lines.append("✅ همه محافظ‌های مهمِ تعریف‌شده در تنظیمات روشن هستند.")
        level = "مناسب بر اساس تنظیمات ذخیره‌شده"
    return level, "\n".join(lines)


def _group_moderation_report(chat_id):
    """Summarize seven-day moderation events without exposing message contents."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    with connect() as db:
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='mg_moderation_events'"
        ).fetchone()
        if not exists:
            return "📊 <b>گزارش عملکرد محافظ‌ها</b>\n━━━━━━━━━━━━━━━━━━\nهنوز رویداد ثبت‌شده‌ای وجود ندارد."
        totals = db.execute(
            "SELECT COUNT(*) AS events, COUNT(DISTINCT user_id) AS users, "
            "COALESCE(SUM(removed),0) AS removed FROM mg_moderation_events "
            "WHERE chat_id=? AND datetime(created_at)>=datetime(?)",
            (str(chat_id), cutoff),
        ).fetchone()
        rows = db.execute(
            "SELECT rule,COUNT(*) AS n,COALESCE(SUM(removed),0) AS removed "
            "FROM mg_moderation_events WHERE chat_id=? AND datetime(created_at)>=datetime(?) "
            "GROUP BY rule ORDER BY n DESC LIMIT 10",
            (str(chat_id), cutoff),
        ).fetchall()
    if not totals or not int(totals['events'] or 0):
        return "📊 <b>گزارش عملکرد محافظ‌ها</b>\n━━━━━━━━━━━━━━━━━━\nدر ۷ روز اخیر رویداد ثبت‌شده‌ای برای این گروه وجود ندارد."
    from moderation_rules import RULES
    lines = [
        "📊 <b>گزارش عملکرد محافظ‌های گروه | ۷ روز اخیر</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"🔎 رویدادهای شناسایی‌شده: <b>{int(totals['events'])}</b>",
        f"👥 اعضای یکتای درگیر: <b>{int(totals['users'])}</b>",
        f"🧹 پیام‌های حذف‌شده: <b>{int(totals['removed'])}</b>",
        f"📈 نرخ حذف موفق: <b>{(100 * int(totals['removed']) // int(totals['events']))}%</b>",
        "",
        "<b>تفکیک بر اساس نوع محافظ</b>",
    ]
    for row in rows:
        rule = str(row['rule'])
        label = RULES.get(rule, {}).get('label', rule)
        lines.append(f"• {html.escape(label)}: <b>{int(row['n'])}</b> رویداد | حذف موفق: {int(row['removed'])}")
    lines.append("\nℹ️ فقط شناسه‌های داخلی، نوع محافظ و نتیجه حذف ذخیره می‌شوند؛ متن پیام اعضا در این گزارش ذخیره یا نمایش داده نمی‌شود.")
    return "\n".join(lines)

def _group_incidents_text(chat_id):
    """Show only recorded system incidents explicitly associated with this group."""
    with connect() as db:
        rows = db.execute(
            "SELECT detail,created_at FROM audit_logs "
            "WHERE action='system_incident' AND detail LIKE ? "
            "ORDER BY id DESC LIMIT 15",
            (f"%chat_id={str(chat_id)};%",),
        ).fetchall()
    if not rows:
        return (
            "🧾 <b>رخدادهای فنی گروه</b>\n━━━━━━━━━━━━━━━━━━\n"
            "رخداد فنی ثبت‌شده‌ای برای این گروه پیدا نشد."
        )
    lines = [
        "🧾 <b>رخدادهای فنی ثبت‌شده گروه</b>",
        "━━━━━━━━━━━━━━━━━━",
    ]
    for row in rows:
        fields = {}
        for part in str(row["detail"] or "").split("; "):
            if "=" in part:
                key, value = part.split("=", 1)
                fields[key] = value
        stamp = str(row["created_at"] or "").replace("T", " ")[:16]
        lines.append(
            f"• شناسه: <code>{html.escape(fields.get('reference', 'نامشخص'))}</code>\n"
            f"بخش: {html.escape(fields.get('component', 'نامشخص'))} | "
            f"نوع: {html.escape(fields.get('type', 'خطا'))}\n"
            f"زمان: {html.escape(stamp)}"
        )
    lines.append("\nجزئیات فنی کامل فقط در گزارش اجرای هاست قابل بررسی است.")
    return "\n".join(lines)


def _group_health_report(bot, chat_id, title):
    """Combine live bot permissions, configured protections and recorded activity."""
    permissions = _bot_permissions_text(bot, chat_id)
    _level, security = _group_security_assessment(chat_id)
    summary = _group_summary(chat_id, title)
    lines = [
        "🩺 <b>ارزیابی سلامت گروه | MASIH GUARD</b>",
        "━━━━━━━━━━━━━━━━━━",
        permissions,
        "",
        security,
        "",
        summary,
        "",
        "ℹ️ این ارزیابی وضعیت تنظیمات ذخیره‌شده و مجوزهای گزارش‌شده توسط بله را نشان می‌دهد؛ تضمین نبود تخلف یا حمله نیست.",
    ]
    if "⚠️" in permissions or "❌" in permissions:
        lines.extend([
            "",
            "🛠️ <b>اقدام پیشنهادی</b>",
            "مجوزهای علامت‌خورده را در تنظیمات مدیران گروه بررسی کنید و پس از اصلاح، گزارش را دوباره بگیرید.",
        ])
    return "\n".join(lines)


def _groups_text():
    with connect() as db:
        rows = db.execute(
            "SELECT chat_id,title,owner_id,access_until,trial_ends_at FROM groups ORDER BY title COLLATE NOCASE LIMIT 50"
        ).fetchall()
    with connect() as db:
        totals = db.execute(
            """SELECT COUNT(*) AS total,
                      SUM(CASE WHEN access_until IS NOT NULL AND access_until>? THEN 1 ELSE 0 END) AS paid_active,
                      SUM(CASE WHEN trial_ends_at IS NOT NULL AND trial_ends_at>? THEN 1 ELSE 0 END) AS trial_active
               FROM groups""", (datetime.now(timezone.utc).isoformat(), datetime.now(timezone.utc).isoformat())
        ).fetchone()
    if not rows:
        return "🗂️ <b>مرکز مدیریت گروه‌ها</b>\n━━━━━━━━━━━━━━━━━━\nهنوز گروهی ثبت نشده است. پس از افزودن ربات و دریافت نخستین پیام، اطلاعات گروه ثبت می‌شود."
    lines = [
        "🗂️ <b>مرکز مدیریت گروه‌ها | MASIH GUARD</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"👥 کل گروه‌های ثبت‌شده: <b>{int(totals['total'] or 0)}</b>",
        f"👑 اشتراک‌های فعال: <b>{int(totals['paid_active'] or 0)}</b>",
        f"🎁 دوره‌های آزمایشی فعال: <b>{int(totals['trial_active'] or 0)}</b>",
        "",
        "<b>فهرست گروه‌ها</b>",
    ]
    now = datetime.now(timezone.utc).isoformat()
    for row in rows:
        until = row["access_until"] or row["trial_ends_at"] or "ثبت‌نشده"
        expiry = str(until)[:10]
        if row["access_until"] and str(row["access_until"]) > now:
            state = "اشتراک فعال"
        elif row["trial_ends_at"] and str(row["trial_ends_at"]) > now:
            state = "دوره آزمایشی فعال"
        else:
            state = "منقضی یا بدون اعتبار"
        lines.append(
            f"• <b>{html.escape(str(row['title'] or 'گروه بدون نام'))}</b> "
            f"| <code>{html.escape(str(row['chat_id']))}</code> "
            f"| وضعیت ثبت‌شده: {state} | پایان اعتبار: {html.escape(expiry)}"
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
    if chat.get("type") == "private" and normalized in {"ارسال نسخه پشتیبان کامل", "خروجی پایگاه داده"}:
        if not _is_owner(actor):
            _send(bot, chat_id, "⛔ تهیه خروجی کامل پایگاه داده فقط برای مالک اصلی سامانه مجاز است.")
            return True
        snapshot = None
        try:
            snapshot = create_database_snapshot()
            bot.send_document(chat_id, snapshot, caption="🛡️ <b>نسخه پشتیبان کامل MASIH GUARD</b>\nاین فایل شامل پایگاه داده سامانه است؛ آن را محرمانه نگهداری کنید.")
            log_action(uid, "full_database_backup_exported", "owner private export")
        except Exception as exc:
            reference = record_incident("database_export", exc, chat_id=chat_id, actor_id=uid)
            _send(bot, chat_id, f"⚠️ تهیه نسخه پشتیبان کامل انجام نشد. شناسه پیگیری: <code>{reference}</code>", parse_mode="HTML")
        finally:
            if snapshot is not None:
                try:
                    os.unlink(snapshot)
                except OSError:
                    pass
        return True
    if chat.get("type") == "private" and normalized == "خطاهای اخیر سامانه":
        if not _is_owner(actor):
            _send(bot, chat_id, "⛔ مشاهده رخدادهای فنی فقط برای مالک اصلی سامانه مجاز است.")
            return True
        _send(bot, chat_id, recent_incidents(), parse_mode="HTML")
        log_action(uid, "system_incidents_viewed", "owner opened incident report")
        return True
    if chat.get("type") == "private" and normalized in {"مرکز گروه‌ها", "گروه‌های من"}:
        if not _is_owner(actor):
            _send(bot, chat_id, "⛔ دسترسی به این بخش به مالک اصلی سامانه محدود شده است.")
            return True
        _send(bot, chat_id, _groups_text())
        log_action(uid, "multi_group_center", "owner opened registered group list")
        return True
    if normalized == "بازیابی نسخه پشتیبان کامل":
        reply = message.get("reply_to_message") or message.get("reply_to") or {}
        document = reply.get("document") or {}
        file_id = document.get("file_id")
        if chat.get("type") != "private" or not _is_owner(actor):
            _send(bot, chat_id, "⛔ بازیابی پایگاه داده فقط در گفت‌وگوی خصوصی مالک اصلی مجاز است.")
            return True
        if not file_id:
            _send(bot, chat_id, "برای بازیابی، به فایل نسخه پشتیبان ارسال‌شده پاسخ دهید و بنویسید «بازیابی نسخه پشتیبان کامل».")
            return True
        try:
            data, _info = bot.download_file(file_id, max_bytes=25 * 1024 * 1024)
            restored_tables = restore_database_snapshot_bytes(data)
            log_action(uid, "full_database_backup_restored", f"tables={restored_tables}")
            _send(bot, chat_id, f"✅ بازیابی پایگاه داده با موفقیت انجام شد.\nتعداد جدول‌های تأییدشده: <b>{restored_tables}</b>\nبرای اطمینان از بارگذاری کامل داده‌ها، ربات را یک‌بار به‌صورت کنترل‌شده راه‌اندازی مجدد کنید.", parse_mode="HTML")
        except Exception as exc:
            reference = record_incident("database_restore", exc, chat_id=chat_id, actor_id=uid)
            _send(bot, chat_id, f"⚠️ فایل بازیابی معتبر نبود یا عملیات انجام نشد؛ پایگاه داده بدون تأیید سلامت جایگزین نمی‌شود. شناسه پیگیری: <code>{reference}</code>", parse_mode="HTML")
        return True
    if chat.get("type") not in GROUP_TYPES:
        return False
    if normalized in {"بررسی مجوزهای ربات", "سلامت گروه", "گزارش سلامت گروه"}:
        if uid is None or is_group_admin(bot, chat_id, uid) is not True:
            _send(bot, chat_id, "⛔ این گزارش فقط برای مدیر تأییدشده همین گروه در دسترس است.")
            return True
        report = (_group_health_report(bot, chat_id, chat.get("title"))
                  if normalized != "بررسی مجوزهای ربات"
                  else _bot_permissions_text(bot, chat_id))
        _send(bot, chat_id, report, parse_mode="HTML")
        log_action(uid, "group_health_reported", f"chat_id={chat_id}; command={normalized}")
        return True
    commands = {"پشتیبان گروه", "بازیابی تنظیمات", "گزارش رویدادهای گروه", "تاریخچه تنظیمات گروه", "رخدادهای امنیتی گروه", "گزارش عملکرد محافظ‌ها", "تحلیل مدیریتی گروه", "تحلیل هوشمند گروه"}
    if normalized not in commands:
        return False
    if uid is None or is_group_admin(bot, chat_id, uid) is not True:
        _send(bot, chat_id, "⛔ فقط مدیر تأییدشده یا مالک همین گروه مجاز به استفاده از این ابزار است.")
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
    elif normalized == "تاریخچه تنظیمات گروه":
        _send(bot, chat_id, _settings_history_text(chat_id))
        log_action(uid, "group_settings_history_viewed", detail)
    elif normalized == "رخدادهای امنیتی گروه":
        _send(bot, chat_id, _group_incidents_text(chat_id), parse_mode="HTML")
        log_action(uid, "group_incidents_viewed", detail)
    elif normalized == "گزارش عملکرد محافظ‌ها":
        _send(bot, chat_id, _group_moderation_report(chat_id), parse_mode="HTML")
        log_action(uid, "group_moderation_report_viewed", detail)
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
