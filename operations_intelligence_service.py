"""Twenty read-only operational intelligence reports for group administrators."""
import html
import logging
from datetime import datetime, timedelta, timezone

from database import connect
from moderation_service import is_group_admin

log = logging.getLogger("masih-guard-operations-intelligence")
GROUP_TYPES = {"group", "supergroup"}
_READY = False


def _ensure():
    global _READY
    if _READY:
        return
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mg_group_message_events(
            chat_id TEXT NOT NULL, message_id TEXT NOT NULL,
            user_id TEXT NOT NULL DEFAULT '', event_at TEXT NOT NULL,
            PRIMARY KEY(chat_id,message_id)
        );
        CREATE TABLE IF NOT EXISTS mg_group_members(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL,
            first_name TEXT NOT NULL DEFAULT '', username TEXT NOT NULL DEFAULT '',
            joined_at TEXT, last_seen TEXT NOT NULL,
            message_count INTEGER NOT NULL DEFAULT 0, last_xp_at TEXT,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE INDEX IF NOT EXISTS idx_mg_ops_events_chat_time
            ON mg_group_message_events(chat_id,event_at);
        CREATE INDEX IF NOT EXISTS idx_mg_ops_members_chat_join
            ON mg_group_members(chat_id,joined_at);
        """)
    _READY = True


def _norm(value):
    table = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يكي", "01234567890123456789یکی")
    return " ".join(str(value or "").translate(table).split()).strip()


def _esc(value, limit=90):
    return html.escape(str(value or "")[:limit])


def _send(bot, chat_id, body):
    bot.send_message(chat_id, body, parse_mode="HTML")


def _admin(bot, chat_id, uid):
    try:
        return uid is not None and is_group_admin(bot, chat_id, uid) is True
    except Exception:
        log.exception("Operations intelligence admin check failed")
        return False


def _has_table(db, name):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _event_counts(chat_id, start, end):
    with connect() as db:
        if not _has_table(db, "mg_group_message_events"):
            return 0, 0
        row = db.execute(
            """SELECT COUNT(*) AS n, COUNT(DISTINCT user_id) AS people
               FROM mg_group_message_events
               WHERE chat_id=? AND event_at>=? AND event_at<? AND user_id<>''""",
            (str(chat_id), start.isoformat(), end.isoformat()),
        ).fetchone()
    return int(row["n"] or 0), int(row["people"] or 0)


def _members(chat_id):
    with connect() as db:
        if not _has_table(db, "mg_group_members"):
            return []
        return db.execute(
            """SELECT user_id,first_name,joined_at,last_seen,message_count
               FROM mg_group_members WHERE chat_id=? ORDER BY last_seen DESC""",
            (str(chat_id),),
        ).fetchall()


def _table_counts(table, chat_id, where="", params=()):
    allowed = {
        "mg_group_warnings": "chat_id",
        "mg_group_appeals": "chat_id",
        "mg_group_cases": "chat_id",
        "mg_group_rules": "chat_id",
        "mg_group_schedules": "chat_id",
        "mg_group_faq": "chat_id",
    }
    if table not in allowed:
        return []
    with connect() as db:
        if not _has_table(db, table):
            return []
        sql = "SELECT * FROM " + table + " WHERE chat_id=?"
        if where:
            sql += " AND " + where
        sql += " ORDER BY id DESC LIMIT 100"
        return db.execute(sql, (str(chat_id),) + tuple(params)).fetchall()


def _period_report(chat_id, days, label):
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=days)
    total, active = _event_counts(chat_id, start, now)
    members = _members(chat_id)
    joined = 0
    for row in members:
        value = row["joined_at"]
        if value:
            try:
                dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if dt >= start:
                    joined += 1
            except (TypeError, ValueError):
                continue
    return (
        f"📊 <b>گزارش {label} گروه</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"💬 پیام‌های ثبت‌شده: <b>{total:,}</b>\n"
        f"👥 اعضای فعال: <b>{active:,}</b>\n"
        f"🆕 ورودهای ثبت‌شده: <b>{joined:,}</b>\n"
        f"🗂 پرونده‌های ثبت‌شده: <b>{len(members):,}</b>\n\n"
        "مبنای گزارش، رویدادهایی است که ربات دریافت کرده؛ داده‌های پیش از فعال بودن رصد قابل بازیابی نیستند."
    )


def _monthly_compare(chat_id):
    now = datetime.now(timezone.utc)
    start_this = now - timedelta(days=30)
    start_prev = now - timedelta(days=60)
    this_n, this_people = _event_counts(chat_id, start_this, now)
    prev_n, prev_people = _event_counts(chat_id, start_prev, start_this)
    def change(a, b):
        if not b:
            return "داده مقایسه‌ای کافی نیست"
        return f"{(a-b)*100.0/b:+.1f}٪"
    return (
        "📈 <b>مقایسه دو بازه ۳۰ روزه</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"پیام‌های بازه اخیر: <b>{this_n:,}</b>\n"
        f"پیام‌های بازه قبل: <b>{prev_n:,}</b>\n"
        f"تغییر پیام‌ها: <b>{change(this_n,prev_n)}</b>\n\n"
        f"اعضای فعال اخیر: <b>{this_people:,}</b>\n"
        f"اعضای فعال قبل: <b>{prev_people:,}</b>\n"
        f"تغییر اعضای فعال: <b>{change(this_people,prev_people)}</b>"
    )


def _weekday_distribution(chat_id):
    start = datetime.now(timezone.utc) - timedelta(days=90)
    with connect() as db:
        if not _has_table(db, "mg_group_message_events"):
            rows = []
        else:
            rows = db.execute(
                """SELECT substr(event_at,1,10) AS day, COUNT(*) AS n
                   FROM mg_group_message_events WHERE chat_id=? AND event_at>=?
                   GROUP BY day ORDER BY day""",
                (str(chat_id), start.isoformat()),
            ).fetchall()
    names = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")
    totals = [0] * 7
    for row in rows:
        try:
            weekday = datetime.fromisoformat(row["day"]).weekday()
            totals[weekday] += int(row["n"])
        except (TypeError, ValueError):
            continue
    if not sum(totals):
        return "برای توزیع روزهای هفته هنوز داده کافی ثبت نشده است."
    return "🗓 <b>توزیع فعالیت در ۹۰ روز اخیر</b>\n" + "\n".join(
        f"• {names[i]}: <b>{totals[i]:,}</b> پیام" for i in range(7)
    )


def _join_trend(chat_id):
    start = datetime.now(timezone.utc) - timedelta(days=30)
    members = _members(chat_id)
    buckets = {}
    for row in members:
        value = row["joined_at"]
        if not value:
            continue
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt >= start:
                key = dt.strftime("%Y-%m-%d")
                buckets[key] = buckets.get(key, 0) + 1
        except (TypeError, ValueError):
            continue
    if not buckets:
        return "برای روند ورود اعضا در ۳۰ روز اخیر داده ثبت‌شده‌ای وجود ندارد."
    return "📥 <b>روند ورود اعضا در ۳۰ روز اخیر</b>\n" + "\n".join(
        f"• {day}: <b>{buckets[day]}</b> عضو" for day in sorted(buckets)[-20:]
    )


def _new_members(chat_id):
    start = datetime.now(timezone.utc) - timedelta(days=7)
    items = []
    for row in _members(chat_id):
        value = row["joined_at"]
        if not value:
            continue
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if dt >= start:
                items.append((dt, row))
        except (TypeError, ValueError):
            continue
    items.sort(key=lambda x: x[0], reverse=True)
    if not items:
        return "در هفت روز اخیر عضو تازه‌وارد ثبت‌شده‌ای نداریم."
    lines = ["🆕 <b>تازه‌واردان هفت روز اخیر</b>"]
    for dt, row in items[:20]:
        lines.append(f"• {_esc(row['first_name'] or row['user_id'])} — {dt.strftime('%Y-%m-%d')}")
    return "\n".join(lines)


def _retention(chat_id):
    start = datetime.now(timezone.utc) - timedelta(days=30)
    eligible = returned = 0
    for row in _members(chat_id):
        value = row["joined_at"]
        if not value:
            continue
        try:
            joined = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if joined < start:
            continue
        eligible += 1
        if int(row["message_count"] or 0) > 0 and row["last_seen"] > value:
            returned += 1
    rate = returned * 100.0 / eligible if eligible else None
    rate_text = f"{rate:.1f}٪" if rate is not None else "داده کافی نیست"
    return (
        "🔁 <b>شاخص بازگشت تازه‌واردان</b>\n"
        f"ورودهای قابل بررسی: <b>{eligible}</b>\n"
        f"اعضایی با پیام ثبت‌شده پس از ورود: <b>{returned}</b>\n"
        f"نرخ بازگشت تقریبی: <b>{rate_text}</b>\n\n"
        "این شاخص فقط از داده‌های پیام ثبت‌شده استفاده می‌کند و حضور واقعی یا خروج اعضا را اثبات نمی‌کند."
    )


def _loyal_members(chat_id):
    start = datetime.now(timezone.utc) - timedelta(days=30)
    with connect() as db:
        if not _has_table(db, "mg_group_message_events"):
            rows = []
        else:
            rows = db.execute(
                """SELECT user_id,COUNT(DISTINCT substr(event_at,1,10)) AS days,
                          COUNT(*) AS messages
                   FROM mg_group_message_events
                   WHERE chat_id=? AND event_at>=? AND user_id<>''
                   GROUP BY user_id HAVING days>=8
                   ORDER BY days DESC,messages DESC LIMIT 15""",
                (str(chat_id), start.isoformat()),
            ).fetchall()
    if not rows:
        return "هنوز عضو واجد شرایط شاخص استمرار فعالیت پیدا نشد."
    people = {str(r["user_id"]): r for r in _members(chat_id)}
    lines = ["🌟 <b>اعضای دارای استمرار فعالیت</b>", "معیار: فعالیت ثبت‌شده در حداقل ۸ روز از ۳۰ روز اخیر."]
    lines.extend(
        f"• {_esc(people.get(str(r['user_id']))['first_name'] if people.get(str(r['user_id'])) else r['user_id'])} — "
        f"{int(r['days'])} روز، {int(r['messages'])} پیام"
        for r in rows
    )
    return "\n".join(lines)


def _participation(chat_id):
    members = _members(chat_id)
    total = len(members)
    start = datetime.now(timezone.utc) - timedelta(days=7)
    _, active = _event_counts(chat_id, start, datetime.now(timezone.utc))
    pct = active * 100.0 / total if total else 0
    return (
        "🧩 <b>شاخص مشارکت هفتگی</b>\n"
        f"اعضای ثبت‌شده: <b>{total}</b>\n"
        f"اعضای دارای پیام در ۷ روز: <b>{active}</b>\n"
        f"نسبت فعالیت ثبت‌شده: <b>{pct:.1f}٪</b>\n\n"
        "این عدد نسبت به اعضای ثبت‌شده در پایگاه ربات محاسبه می‌شود، نه شمار رسمی اعضای فعلی گروه."
    )


def _quiet_hours(chat_id):
    start = datetime.now(timezone.utc) - timedelta(days=30)
    with connect() as db:
        if not _has_table(db, "mg_group_message_events"):
            rows = []
        else:
            rows = db.execute(
                """SELECT CAST(substr(event_at,12,2) AS INTEGER) AS hour,COUNT(*) AS n
                   FROM mg_group_message_events WHERE chat_id=? AND event_at>=?
                   GROUP BY hour ORDER BY n ASC,hour ASC LIMIT 5""",
                (str(chat_id), start.isoformat()),
            ).fetchall()
    if not rows:
        return "داده کافی برای محاسبه ساعات کم‌ترافیک وجود ندارد."
    return "🌙 <b>ساعات کم‌ترافیک ۳۰ روز اخیر (UTC)</b>\n" + "\n".join(
        f"• {int(r['hour']):02d}:۰۰ — {int(r['n'])} پیام" for r in rows
    )


def _warning_stats(chat_id):
    rows = _table_counts("mg_group_warnings", chat_id)
    if not rows:
        return "هنوز داده اخطار ثبت نشده یا جدول اخطارها موجود نیست."
    active = sum(int(r["active"] or 0) for r in rows)
    return (
        "⚖️ <b>آمار اخطارهای گروه</b>\n"
        f"تعداد اخطارهای اخیر (حداکثر ۱۰۰): <b>{len(rows)}</b>\n"
        f"اخطارهای فعال در همین فهرست: <b>{active}</b>\n"
        f"اخطارهای غیرفعال: <b>{len(rows)-active}</b>"
    )


def _appeal_stats(chat_id):
    rows = _table_counts("mg_group_appeals", chat_id)
    if not rows:
        return "اعتراض ثبت‌شده‌ای در دسترس نیست."
    opened = sum(1 for r in rows if str(r["status"]) == "open")
    return (
        "📨 <b>وضعیت اعتراض‌ها</b>\n"
        f"اعتراض‌های اخیر: <b>{len(rows)}</b>\n"
        f"در انتظار بررسی: <b>{opened}</b>\n"
        f"بررسی‌شده/بسته: <b>{len(rows)-opened}</b>"
    )


def _stale_appeals(chat_id):
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
    rows = _table_counts("mg_group_appeals", chat_id, "status='open' AND created_at<?", (cutoff,))
    if not rows:
        return "🟢 اعتراض بازی که بیش از ۴۸ ساعت در انتظار باشد پیدا نشد."
    lines = ["⏳ <b>اعتراض‌های در انتظار بیش از ۴۸ ساعت</b>"]
    lines.extend(f"• اعتراض #{int(r['id'])} — کاربر <code>{_esc(r['user_id'],32)}</code>" for r in rows[:20])
    return "\n".join(lines)


def _stale_cases(chat_id):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    rows = _table_counts("mg_group_cases", chat_id, "status='open' AND created_at<?", (cutoff,))
    if not rows:
        return "🟢 پرونده بازی با عمر بیش از ۷ روز پیدا نشد."
    lines = ["📂 <b>پرونده‌های باز قدیمی</b>"]
    lines.extend(f"• پرونده #{int(r['id'])} — {_esc(r['body'],100)}" for r in rows[:20])
    return "\n".join(lines)


def _appeal_sla(chat_id):
    rows = _table_counts("mg_group_appeals", chat_id, "status<>'open' AND reviewed_at IS NOT NULL")
    durations = []
    for row in rows:
        try:
            created = datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))
            reviewed = datetime.fromisoformat(str(row["reviewed_at"]).replace("Z", "+00:00"))
            durations.append(max(0.0, (reviewed-created).total_seconds()/3600.0))
        except (TypeError, ValueError):
            continue
    if not durations:
        return "برای محاسبه زمان رسیدگی، اعتراض بررسی‌شده با زمان ثبت معتبر وجود ندارد."
    average = sum(durations)/len(durations)
    return (
        "⏱ <b>میانگین زمان رسیدگی به اعتراض‌ها</b>\\n"
        f"اعتراض‌های قابل محاسبه: <b>{len(durations)}</b>\\n"
        f"میانگین زمان رسیدگی: <b>{average:.1f} ساعت</b>\\n"
        f"سریع‌ترین رسیدگی: <b>{min(durations):.1f} ساعت</b>\\n"
        f"طولانی‌ترین رسیدگی: <b>{max(durations):.1f} ساعت</b>"
    )


def _case_stats(chat_id):
    rows = _table_counts("mg_group_cases", chat_id)
    opened = sum(1 for r in rows if str(r["status"]) == "open")
    return (
        "📁 <b>آمار پرونده‌های مدیریتی</b>\n"
        f"پرونده‌های اخیر (حداکثر ۱۰۰): <b>{len(rows)}</b>\n"
        f"باز: <b>{opened}</b> | بسته: <b>{len(rows)-opened}</b>"
        if rows else "هنوز پرونده مدیریتی ثبت نشده است."
    )


def _automation_stats(chat_id):
    rules = _table_counts("mg_group_rules", chat_id)
    with connect() as db:
        automations = []
        if _has_table(db, "mgp_automations"):
            automations = db.execute(
                "SELECT enabled FROM mgp_automations WHERE chat_id=? ORDER BY created_at DESC LIMIT 100",
                (str(chat_id),),
            ).fetchall()
    enabled = sum(int(r["enabled"] or 0) for r in rules) + sum(int(r["enabled"] or 0) for r in automations)
    total = len(rules) + len(automations)
    return f"⚙️ <b>وضعیت اتوماسیون‌ها</b>\nقوانین و پاسخ‌های خودکار: <b>{total}</b>\nفعال: <b>{enabled}</b>\nغیرفعال: <b>{total-enabled}</b>"


def _schedule_stats(chat_id):
    rows = _table_counts("mg_group_schedules", chat_id)
    statuses = {}
    for row in rows:
        key = str(row["status"])
        statuses[key] = statuses.get(key, 0) + 1
    if not rows:
        return "پیام زمان‌بندی‌شده‌ای ثبت نشده است."
    return "🗓 <b>وضعیت زمان‌بندی پیام‌ها</b>\n" + "\n".join(
        f"• {key}: <b>{value}</b>" for key, value in sorted(statuses.items())
    )


def _faq_stats(chat_id):
    rows = _table_counts("mg_group_faq", chat_id)
    return (
        "📚 <b>آمار پایگاه پرسش‌های متداول</b>\n"
        f"پرسش‌های ثبت‌شده: <b>{len(rows)}</b>"
        if rows else "هنوز پرسش متداولی ثبت نشده است."
    )


def _full_status(chat_id):
    now = datetime.now(timezone.utc)
    messages, active = _event_counts(chat_id, now-timedelta(days=7), now)
    members = _members(chat_id)
    warnings = _table_counts("mg_group_warnings", chat_id)
    appeals = _table_counts("mg_group_appeals", chat_id)
    cases = _table_counts("mg_group_cases", chat_id)
    rules = _table_counts("mg_group_rules", chat_id)
    schedules = _table_counts("mg_group_schedules", chat_id)
    return (
        "🧭 <b>وضعیت یکپارچه گروه</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"اعضای ثبت‌شده: <b>{len(members)}</b>\n"
        f"پیام‌های ۷ روز: <b>{messages}</b>\n"
        f"اعضای فعال ۷ روز: <b>{active}</b>\n"
        f"اخطارهای اخیر: <b>{len(warnings)}</b>\n"
        f"اعتراض‌های اخیر: <b>{len(appeals)}</b>\n"
        f"پرونده‌های اخیر: <b>{len(cases)}</b>\n"
        f"قوانین خودکار: <b>{len(rules)}</b>\n"
        f"پیام‌های زمان‌بندی‌شده: <b>{len(schedules)}</b>\n\n"
        "این گزارش شاخص‌های موجود در پایگاه ربات را نشان می‌دهد و جایگزین وضعیت رسمی گروه در بله نیست."
    )


_COMMANDS = {
    "گزارش 24 ساعته": lambda c: _period_report(c, 1, "۲۴ ساعت"),
    "گزارش 30 روزه": lambda c: _period_report(c, 30, "۳۰ روزه"),
    "مقایسه ماهانه": _monthly_compare,
    "توزیع روزهای هفته": _weekday_distribution,
    "روند ورود اعضا": _join_trend,
    "تازه‌واردان هفته": _new_members,
    "نرخ بازگشت تازه‌واردان": _retention,
    "اعضای بااستمرار": _loyal_members,
    "شاخص مشارکت": _participation,
    "ساعات کم‌ترافیک": _quiet_hours,
    "آمار اخطارهای گروه": _warning_stats,
    "آمار اعتراض‌ها": _appeal_stats,
    "میانگین رسیدگی اعتراض": _appeal_sla,
    "اعتراض‌های معطل": _stale_appeals,
    "پرونده‌های قدیمی": _stale_cases,
    "آمار پرونده‌ها": _case_stats,
    "وضعیت اتوماسیون‌ها": _automation_stats,
    "وضعیت زمان‌بندی‌ها": _schedule_stats,
    "آمار پرسش‌های متداول": _faq_stats,
    "وضعیت یکپارچه گروه": _full_status,
}
_HELP = (
    "🧠 <b>مرکز عملیات پیشرفته — ۲۰ گزارش</b>\n"
    "۱) گزارش ۲۴ ساعته\n۲) گزارش ۳۰ روزه\n۳) مقایسه ماهانه\n"
    "۴) توزیع روزهای هفته\n۵) روند ورود اعضا\n۶) تازه‌واردان هفته\n"
    "۷) نرخ بازگشت تازه‌واردان\n۸) اعضای بااستمرار\n۹) شاخص مشارکت\n"
    "۱۰) ساعات کم‌ترافیک\n۱۱) آمار اخطارهای گروه\n۱۲) آمار اعتراض‌ها\n"
    "۱۳) میانگین رسیدگی اعتراض\n۱۴) اعتراض‌های معطل\n۱۵) پرونده‌های قدیمی\n"
    "۱۶) آمار پرونده‌ها\n۱۷) وضعیت اتوماسیون‌ها\n۱۸) وضعیت زمان‌بندی‌ها\n"
    "۱۹) آمار پرسش‌های متداول\n۲۰) وضعیت یکپارچه گروه\n\n"
    "تمام گزارش‌ها فقط‌خواندنی‌اند و به داده‌های ثبت‌شده ربات محدود می‌شوند."
)


def handle_message(bot, message):
    text = _norm(message.get("text") or "")
    if not text:
        return False
    chat = message.get("chat") or {}
    if chat.get("type") not in GROUP_TYPES or chat.get("id") is None:
        return False
    command = text
    if command not in _COMMANDS and command not in {"مرکز عملیات", "راهنمای مرکز عملیات"}:
        return False
    sender = message.get("from") or message.get("from_user") or {}
    if not _admin(bot, chat["id"], sender.get("id")):
        _send(bot, chat["id"], "⛔ این مرکز فقط برای مدیران تأییدشده همین گروه فعال است.")
        return True
    _ensure()
    if command in {"مرکز عملیات", "راهنمای مرکز عملیات"}:
        _send(bot, chat["id"], _HELP)
    else:
        _send(bot, chat["id"], _COMMANDS[command](chat["id"]))
    return True
