"""Premium operations: monthly group league, safe moderation presets and owner health checks."""
import html
import sqlite3
import shutil
import os
from datetime import datetime, timedelta, timezone

from config import OWNER_ID, OWNER_USERNAME, DB_PATH
from maintenance_service import get_backup_status
from database import connect, get_group_settings, set_group_settings, log_action
from moderation_service import is_group_admin
from moderation_rules import DEFAULTS, RULES, normalize

GROUP_TYPES = {"group", "supergroup"}
PRESETS = {
    "دوستانه": {"filters": {"adult", "link", "invite", "shortlink", "scam", "phishing", "fake_support", "fake_identity", "files", "gambling", "crypto", "giveaway"}, "flood": False, "commands": False, "strict": False},
    "استاندارد": {"filters": set(DEFAULTS), "flood": True, "commands": False, "strict": False},
    "سختگیرانه": {"filters": set(DEFAULTS), "flood": True, "commands": True, "strict": True},
}
BASE_TABLES = {"users", "groups", "audit_logs", "settings", "bot_admins"}


def _is_owner(actor):
    username = str(actor.get("username") or actor.get("user_name") or "").lstrip("@").casefold()
    return bool((OWNER_ID and str(actor.get("id")) == str(OWNER_ID)) or
                (OWNER_USERNAME and username == str(OWNER_USERNAME).lstrip("@").casefold()))


def _send(bot, chat_id, body):
    bot.send_message(chat_id, body, parse_mode="HTML")


def _monthly_league(chat_id):
    start = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    with connect() as db:
        rows = db.execute(
            """SELECT e.user_id, COUNT(*) AS messages,
                      COALESCE(NULLIF(m.first_name,''),NULLIF(m.username,''),'عضو') AS display_name
               FROM mg_group_message_events e
               LEFT JOIN mg_group_members m
                 ON m.chat_id=e.chat_id AND m.user_id=e.user_id
               WHERE e.chat_id=? AND e.event_at>=? AND e.user_id<>''
               GROUP BY e.user_id
               ORDER BY messages DESC,e.user_id ASC LIMIT 10""",
            (str(chat_id), start),
        ).fetchall()
        total = db.execute(
            "SELECT COUNT(*) AS n FROM mg_group_message_events WHERE chat_id=? AND event_at>=?",
            (str(chat_id), start),
        ).fetchone()["n"]
    medals = ("🥇", "🥈", "🥉")
    lines = [
        "🏆 <b>لیگ ماهانه MASIH GUARD</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"💬 پیام‌های ثبت‌شده در ۳۰ روز اخیر: <b>{int(total or 0)}</b>",
        "رتبه‌بندی فقط بر پایه پیام‌های یکتای دریافت‌شده توسط ربات است.",
        "",
    ]
    for index, row in enumerate(rows):
        name = html.escape(str(row["display_name"] or "عضو")[:40])
        prefix = medals[index] if index < len(medals) else f"{index + 1}."
        lines.append(f"{prefix} {name} — <b>{int(row['messages'])}</b> پیام")
    if not rows:
        lines.append("هنوز داده کافی برای لیگ ماهانه ثبت نشده است.")
    lines.append("\nاین لیگ امتیاز نقدی یا شرط‌بندی ندارد.")
    return "\n".join(lines)


def _health_report():
    checks = []
    with connect() as db:
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        missing = sorted(BASE_TABLES - tables)
        checks.append(("سلامت ساختار دیتابیس", integrity == "ok", str(integrity)))
        checks.append(("جدول‌های اصلی", not missing, "کامل" if not missing else "کمبود: " + ", ".join(missing)))
        if "mg_group_message_events" in tables:
            db.execute("SELECT COUNT(*) FROM mg_group_message_events").fetchone()
            checks.append(("ثبت فعالیت گروه", True, "جدول در دسترس است"))
        else:
            checks.append(("ثبت فعالیت گروه", True, "پس از نخستین پیام گروه ایجاد می‌شود"))
    backup = get_backup_status()
    backup_ok = bool(backup.get("count") and backup.get("latest"))
    checks.append((
        "پشتیبان روزانه پایگاه داده", backup_ok,
        ("آخرین نسخه: " + str(backup.get("latest")) + " | تعداد نسخه‌ها: " + str(backup.get("count")))
        if backup_ok else "هنوز نسخه پشتیبان معتبر ثبت نشده است",
    ))
    disk = shutil.disk_usage(DB_PATH.parent)
    free_mb = disk.free // (1024 * 1024)
    checks.append(("فضای آزاد دیسک", free_mb >= 150, f"{free_mb} مگابایت آزاد"))
    db_size = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    checks.append(("حجم پایگاه داده", True, f"{db_size // 1024} کیلوبایت"))
    delivery_enabled = (
        bool(OWNER_ID)
        and os.getenv("DATABASE_BACKUP_DELIVERY", "1").strip().casefold() not in {"0", "false", "no", "off"}
    )
    with connect() as db:
        delivered = db.execute(
            "SELECT value FROM settings WHERE key='database_backup_delivery_success_day'"
        ).fetchone()
    checks.append((
        "ارسال خارج از هاست به مالک",
        delivery_enabled,
        ("آخرین ارسال موفق: " + str(delivered["value"])) if delivered else
        ("فعال؛ هنوز ارسال موفقی ثبت نشده است" if delivery_enabled else "غیرفعال یا شناسه مالک تنظیم نشده است"),
    ))
    lines = ["🩺 <b>گزارش سلامت MASIH GUARD</b>", "━━━━━━━━━━━━━━━━━━"]
    for title, ok, detail in checks:
        lines.append(f"{'✅' if ok else '⚠️'} {title}: {html.escape(detail)}")
    lines.append("\nاین بررسی اطلاعات محرمانه یا توکن ربات را نمایش نمی‌دهد.")
    return "\n".join(lines), all(item[1] for item in checks)


def handle_premium_operations_message(bot, message):
    chat = message.get("chat") or {}
    actor = message.get("from") or message.get("from_user") or {}
    chat_id = chat.get("id")
    if chat_id is None:
        return False
    text = normalize(message.get("text") or "")

    if chat.get("type") == "private" and text in {"سلامت ربات", "وضعیت سلامت ربات"}:
        if not _is_owner(actor):
            _send(bot, chat_id, "⛔ گزارش سلامت سامانه فقط برای مالک اصلی ربات در دسترس است.")
            return True
        try:
            report, healthy = _health_report()
            _send(bot, chat_id, report)
            log_action(actor.get("id"), "system_health_check", "healthy" if healthy else "warning")
        except (sqlite3.Error, OSError):
            _send(bot, chat_id, "⚠️ بررسی دیتابیس کامل نشد. جزئیات فنی فقط در گزارش سرور ثبت می‌شود.")
        return True

    if chat.get("type") not in GROUP_TYPES:
        return False

    if text == "لیگ ماهانه":
        try:
            _send(bot, chat_id, _monthly_league(chat_id))
        except sqlite3.Error:
            _send(bot, chat_id, "⚠️ داده‌های لیگ ماهانه فعلاً در دسترس نیست؛ بعداً دوباره تلاش کن.")
        return True

    preset = None
    for name in PRESETS:
        if text == f"قالب امنیتی {name}":
            preset = name
            break
    if preset is None:
        return False

    if actor.get("id") is None or is_group_admin(bot, chat_id, actor.get("id")) is not True:
        _send(bot, chat_id, "⛔ تغییر قالب امنیتی فقط برای مدیر تأییدشده همین گروه مجاز است.")
        return True

    settings = get_group_settings(chat_id)
    if not isinstance(settings, dict):
        settings = {}
    saved_filters = settings.get("moderation_filters")
    filters = dict(saved_filters) if isinstance(saved_filters, dict) else {}
    profile = PRESETS[preset]
    for key in RULES:
        filters[key] = key in profile["filters"]
    settings["moderation_filters"] = filters
    settings["moderation_extra_filters"] = {"flood": profile["flood"], "commands": profile["commands"]}
    settings["strict_moderation_mode"] = profile["strict"]
    set_group_settings(chat_id, settings)
    log_action(actor.get("id"), "group_security_preset", f"chat_id={chat_id}; preset={preset}")
    _send(bot, chat_id, f"🛡️ قالب امنیتی <b>{preset}</b> برای این گروه ذخیره شد.\n"
          "تنظیمات دیگر گروه دست‌نخورده باقی ماندند.")
    return True
