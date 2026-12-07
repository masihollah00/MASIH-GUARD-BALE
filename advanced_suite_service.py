"""Advanced 15-feature suite for MASIH GUARD.

Group data is tenant-scoped. Destructive moderation is never performed by this
module; review items and incident mode are administrative workflows only.
"""
import base64
import html
import json
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from config import OWNER_ID, OWNER_USERNAME
from database import connect, get_group_settings, set_group_settings
from moderation_service import is_group_admin

log = logging.getLogger("masih-guard-advanced-suite")
_GROUPS = ("group", "supergroup")
_READY = False
_MAX_TEXT = 1800


def _now():
    return datetime.now(timezone.utc)


def _iso(value=None):
    return (value or _now()).isoformat()


def _ensure():
    global _READY
    if _READY:
        return
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mgx_review_queue(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            reporter_id TEXT NOT NULL, body TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL,
            reviewed_by TEXT, reviewed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_mgx_review ON mgx_review_queue(chat_id,status,id);
        CREATE TABLE IF NOT EXISTS mgx_role_grants(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL, role TEXT NOT NULL,
            granted_by TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS mgx_snapshots(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            created_by TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mgx_tickets(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
            chat_id TEXT NOT NULL DEFAULT '', subject TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_mgx_tickets ON mgx_tickets(status,id);
        CREATE TABLE IF NOT EXISTS mgx_achievements(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL, code TEXT NOT NULL,
            awarded_at TEXT NOT NULL, PRIMARY KEY(chat_id,user_id,code)
        );
        CREATE TABLE IF NOT EXISTS mg_group_missions(
            chat_id TEXT PRIMARY KEY, goal INTEGER NOT NULL,
            created_by TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mgx_appeals(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            user_id TEXT NOT NULL, body TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL,
            reviewed_by TEXT, reviewed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS mgx_audit(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            actor_id TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """)
    _READY = True


def _norm(value):
    table = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يكي", "01234567890123456789یکی")
    return " ".join(str(value or "").translate(table).split()).strip()


def _send(bot, chat_id, body):
    return bot.send_message(chat_id, body, parse_mode="HTML")


def _esc(value, limit=300):
    return html.escape(str(value or "")[:limit])


def _owner(sender):
    uid = sender.get("id")
    username = str(sender.get("username") or sender.get("user_name") or "").lstrip("@").casefold()
    return bool((OWNER_ID and str(uid) == str(OWNER_ID)) or
                (OWNER_USERNAME and username == str(OWNER_USERNAME).lstrip("@").casefold()))


def _admin(bot, chat_id, uid):
    try:
        return is_group_admin(bot, chat_id, uid) is True
    except Exception:
        log.exception("Group admin verification failed")
        return False


def _group(message):
    chat = message.get("chat") or {}
    return chat if chat.get("type") in _GROUPS else None


def _audit(chat_id, actor, action, detail=""):
    _ensure()
    with connect() as db:
        db.execute(
            "INSERT INTO mgx_audit(chat_id,actor_id,action,detail,created_at) VALUES(?,?,?,?,?)",
            (str(chat_id), str(actor), str(action)[:80], str(detail)[:500], _iso()),
        )


def _need_admin(bot, message, allowed_roles=()):
    chat = _group(message)
    sender = message.get("from") or message.get("from_user") or {}
    if not chat:
        _send(bot, (message.get("chat") or {}).get("id"), "این فرمان باید داخل گروه اجرا شود.")
        return None
    verified = _owner(sender) or _admin(bot, chat.get("id"), sender.get("id"))
    delegated = bool(allowed_roles and _role_allowed(chat.get("id"), sender.get("id"), "") in allowed_roles)
    # Delegated roles only unlock read-only commands selected by the caller.
    if not (verified or delegated):
        _send(bot, chat["id"], "⛔ دسترسی این فرمان برای حساب شما ثبت نشده است.")
        return None
    return chat


def _settings(chat_id):
    data = get_group_settings(chat_id)
    return data if isinstance(data, dict) else {}


def _set_settings(chat_id, data):
    set_group_settings(chat_id, data)


def _snapshot(chat_id, actor):
    settings = _settings(chat_id)
    payload = json.dumps(settings, ensure_ascii=False, sort_keys=True)
    with connect() as db:
        cur = db.execute(
            "INSERT INTO mgx_snapshots(chat_id,created_by,payload,created_at) VALUES(?,?,?,?)",
            (str(chat_id), str(actor), payload, _iso()),
        )
        return cur.lastrowid


def _activity(chat_id, days=7):
    _ensure()
    try:
        start = (_now() - timedelta(days=days)).isoformat()
        with connect() as db:
            row = db.execute(
                "SELECT COUNT(*) AS members,COALESCE(SUM(message_count),0) AS messages,"
                "SUM(CASE WHEN last_seen>=? THEN 1 ELSE 0 END) AS active "
                "FROM mg_group_members WHERE chat_id=?",
                (start, str(chat_id)),
            ).fetchone()
            hours = db.execute(
                "SELECT substr(event_at,12,2) AS hour,COUNT(*) AS n "
                "FROM mg_group_message_events WHERE chat_id=? AND event_at>=? "
                "GROUP BY hour ORDER BY hour",
                (str(chat_id), start),
            ).fetchall()
        return row, hours
    except Exception:
        log.exception("Activity map query unavailable")
        return None, []


def _role_allowed(chat_id, uid, role):
    _ensure()
    with connect() as db:
        row = db.execute(
            "SELECT role FROM mgx_role_grants WHERE chat_id=? AND user_id=?",
            (str(chat_id), str(uid)),
        ).fetchone()
    return row["role"] if row else ""


def _dispatch_ticket(bot, chat_id, uid, text):
    if text == "تیکت من" or text.startswith("تیکت پاسخ "):
        return False
    match = re.fullmatch(r"تیکت\s+(.+)", text, re.S)
    if not match:
        return False
    raw = match.group(1).strip()
    if "|" in raw:
        subject, body = (part.strip() for part in raw.split("|", 1))
    else:
        subject, body = raw, ""
    subject = subject[:100]
    body = body[:1000]
    if len(subject) < 3:
        _send(bot, chat_id, "موضوع تیکت باید حداقل ۳ نویسه باشد.")
        return True
    _ensure()
    with connect() as db:
        open_count = db.execute(
            "SELECT COUNT(*) FROM mgx_tickets WHERE user_id=? AND status='open'",
            (str(uid),),
        ).fetchone()[0]
        if int(open_count or 0) >= 3:
            _send(bot, chat_id, "حداکثر ۳ تیکت باز می‌توانی داشته باشی؛ ابتدا پاسخ تیکت‌های قبلی را پیگیری کن.")
            return True
        cur = db.execute(
            "INSERT INTO mgx_tickets(user_id,subject,body,created_at,updated_at) VALUES(?,?,?,?,?)",
            (str(uid), subject, body, _iso(), _iso()),
        )
    _send(bot, chat_id, "✅ تیکت شما با شماره <code>#%s</code> ثبت شد. پاسخ از همین گفت‌وگو پیگیری می‌شود." % cur.lastrowid)
    if OWNER_ID:
        try:
            note = "🎧 <b>تیکت تازه MASIH GUARD</b>\nشماره: <code>#%s</code>\nکاربر: <code>%s</code>\nموضوع: %s\nتوضیحات: %s" % (cur.lastrowid, _esc(uid, 40), _esc(subject, 100), _esc(body or "بدون توضیحات", 700))
            _send(bot, OWNER_ID, note)
        except Exception:
            log.info("Could not notify owner about new ticket")
    return True


def _group_command(bot, message, text):
    read_roles = {
        "نقشه فعالیت": ("observer", "senior"),
        "رفتار مشکوک": ("security", "senior"),
        "فعالیت ساعتی": ("observer", "senior"),
        "دستاوردها": ("observer", "senior"),
        "صف بررسی": ("security", "senior"),
        "اعتراض‌ها": ("security", "senior"),
        "بحران وضعیت": ("security", "senior"),
        "اتوماسیون‌ها": ("content", "senior"),
    }
    chat = _need_admin(bot, message, read_roles.get(text, ()))
    if not chat:
        return True
    chat_id = str(chat["id"])
    sender = message.get("from") or message.get("from_user") or {}
    uid = sender.get("id")
    title = str(chat.get("title") or "گروه")

    if text == "تیکت‌ها":
        _send(bot, chat_id, "برای حفظ حریم خصوصی، فهرست تیکت‌ها فقط در گفت‌وگوی خصوصی مالک نمایش داده می‌شود.")
        return True
    if text.startswith("تیکت پاسخ "):
        _send(bot, chat_id, "برای حفظ حریم خصوصی، پاسخ به تیکت را فقط در گفت‌وگوی خصوصی مالک با فرمان «تیکت پاسخ شماره | متن» بفرست.")
        return True

    if text in ("بحران", "بحران روشن"):
        settings = _settings(chat_id)
        if not settings.get("mgx_incident_mode"):
            settings["mgx_previous_strict_mode"] = bool(settings.get("strict_moderation_mode"))
            settings["mgx_previous_extra_filters"] = settings.get("moderation_extra_filters")
        extra = settings.get("moderation_extra_filters")
        extra = dict(extra) if isinstance(extra, dict) else {}
        extra["flood"] = True
        extra["commands"] = True
        settings["moderation_extra_filters"] = extra
        settings["mgx_incident_mode"] = True
        settings["mgx_incident_started"] = _iso()
        settings["strict_moderation_mode"] = True
        _set_settings(chat_id, settings)
        _audit(chat_id, uid, "incident_on")
        _send(bot, chat_id, "🚨 <b>حالت اضطراری روشن شد.</b>\nکنترل ضدسیل و فرمان‌ها سخت‌گیرانه‌تر می‌شود؛ پیام‌هایی که فیلترهای فعال تخلف تشخیص دهند ممکن است حذف شوند. این حالت به‌تنهایی عضو را بن یا ساکت نمی‌کند.\nبرای پایان: <code>بحران خاموش</code>")
        return True

    if text == "بحران خاموش":
        settings = _settings(chat_id)
        if not settings.get("mgx_incident_mode"):
            _send(bot, chat_id, "حالت اضطراری از قبل خاموش است؛ تنظیمات امنیتی قبلی تغییری نکرد.")
            return True
        settings["mgx_incident_mode"] = False
        settings["strict_moderation_mode"] = bool(settings.pop("mgx_previous_strict_mode", False))
        if "mgx_previous_extra_filters" in settings:
            settings["moderation_extra_filters"] = settings.pop("mgx_previous_extra_filters")
        _set_settings(chat_id, settings)
        _audit(chat_id, uid, "incident_off")
        _send(bot, chat_id, "✅ حالت اضطراری خاموش شد.")
        return True

    if text == "بحران وضعیت":
        active = bool(_settings(chat_id).get("mgx_incident_mode"))
        _send(bot, chat_id, "وضعیت بحران: <b>%s</b>" % ("فعال" if active else "خاموش"))
        return True

    match = re.fullmatch(r"(?:گزارش مشکوک|بررسی مشکوک)\s+(.+)", text, re.S)
    if match:
        body = match.group(1).strip()[:_MAX_TEXT]
        if len(body) < 3:
            _send(bot, chat_id, "متن گزارش خیلی کوتاه است.")
            return True
        _ensure()
        with connect() as db:
            cur = db.execute(
                "INSERT INTO mgx_review_queue(chat_id,reporter_id,body,created_at) VALUES(?,?,?,?)",
                (chat_id, str(uid), body, _iso()),
            )
        _audit(chat_id, uid, "review_reported", "case=%s" % cur.lastrowid)
        _send(bot, chat_id, "📝 گزارش برای بررسی مدیران ثبت شد. شماره پرونده: <code>#%s</code>" % cur.lastrowid)
        return True

    if text == "صف بررسی":
        _ensure()
        with connect() as db:
            rows = db.execute(
                "SELECT id,reporter_id,body,created_at FROM mgx_review_queue "
                "WHERE chat_id=? AND status='pending' ORDER BY id DESC LIMIT 15",
                (chat_id,),
            ).fetchall()
        lines = ["<b>📥 صف بررسی گزارش‌ها</b>"]
        lines += ["#%s | گزارش‌دهنده %s\n%s" % (r["id"], _esc(r["reporter_id"], 40), _esc(r["body"], 180)) for r in rows]
        _send(bot, chat_id, "\n\n".join(lines) if rows else "صف بررسی خالی است.")
        return True

    match = re.fullmatch(r"(تأیید بررسی|تایید بررسی|رد بررسی)\s+(\d+)", text)
    if match:
        case_id = int(match.group(2))
        status = "approved" if match.group(1) != "رد بررسی" else "rejected"
        _ensure()
        with connect() as db:
            cur = db.execute(
                "UPDATE mgx_review_queue SET status=?,reviewed_by=?,reviewed_at=? "
                "WHERE id=? AND chat_id=? AND status='pending'",
                (status, str(uid), _iso(), case_id, chat_id),
            )
        _audit(chat_id, uid, "review_" + status, "case=%s" % case_id)
        _send(bot, chat_id, "✅ نتیجه پرونده #%s ثبت شد." % case_id if cur.rowcount else "پرونده باز معتبری پیدا نشد.")
        return True

    if text == "رفتار مشکوک":
        start = (_now() - timedelta(days=7)).isoformat()
        pattern = "%chat_id=" + chat_id + ";%"
        with connect() as db:
            total = db.execute(
                "SELECT COUNT(*) FROM audit_logs WHERE action='content_moderation' AND detail LIKE ? AND created_at>=?",
                (pattern, start),
            ).fetchone()[0]
            rows = db.execute(
                "SELECT created_at,actor_id FROM audit_logs WHERE action='content_moderation' AND detail LIKE ? AND created_at>=? ORDER BY id DESC LIMIT 10",
                (pattern, start),
            ).fetchall()
        details = ["%s | شناسه عضو %s" % (r["created_at"][:16], _esc(r["actor_id"], 30)) for r in rows]
        _send(bot, chat_id, "<b>🧠 گزارش رفتارهای مشکوک</b>\nتعداد رویدادهای ثبت‌شده در ۷ روز اخیر: <b>%s</b>\n%s\n\nاین گزارش از ثبت تخلف‌های فیلترهای موجود ربات استفاده می‌کند؛ تشخیص‌ها قطعی نیستند و برای بررسی انسانی‌اند." % (total, "\n".join(details) if details else "رویداد ثبت‌شده‌ای وجود ندارد."))
        return True

    if text in ("نقشه فعالیت", "فعالیت ساعتی"):
        row, hours = _activity(chat_id, 7)
        if row is None:
            _send(bot, chat_id, "داده‌های آماری هنوز در دسترس نیستند.")
        else:
            busiest = max(hours, key=lambda x: int(x["n"] or 0)) if hours else None
            bars = ["%s:00  %s" % (h["hour"], "▰" * min(20, int(h["n"] or 0))) for h in hours]
            _send(bot, chat_id,
                  "<b>🗺 نقشه فعالیت ۷ روز اخیر</b>\n"
                  "اعضای ثبت‌شده: <b>%s</b> | فعال: <b>%s</b>\nپیام‌های ثبت‌شده: <b>%s</b>\n"
                  "شلوغ‌ترین ساعت: <b>%s</b>\n\n%s\n\n"
                  "آمار فقط از پیام‌هایی است که ربات دریافت و ثبت کرده است." %
                  (row["members"] or 0, row["active"] or 0, row["messages"] or 0,
                   (str(busiest["hour"]) + ":00") if busiest else "داده کافی نیست",
                   "\n".join(bars) if bars else "هنوز داده ساعتی ثبت نشده است."))
        return True

    match = re.fullmatch(r"نقش (ناظر|محتوا|امنیت|ارشد) (\d+)", text)
    if match:
        role_map = {"ناظر": "observer", "محتوا": "content", "امنیت": "security", "ارشد": "senior"}
        role = role_map[match.group(1)]
        target = match.group(2)
        _ensure()
        with connect() as db:
            db.execute(
                "INSERT INTO mgx_role_grants(chat_id,user_id,role,granted_by,created_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(chat_id,user_id) DO UPDATE SET role=excluded.role,granted_by=excluded.granted_by,created_at=excluded.created_at",
                (chat_id, target, role, str(uid), _iso()),
            )
        _audit(chat_id, uid, "role_grant", "%s:%s" % (target, role))
        _send(bot, chat_id, "✅ نقش %s برای شناسه <code>%s</code> ثبت شد. این نقش‌ها فعلاً برچسب دسترسی داخلی‌اند و جایگزین مجوزهای واقعی مدیر گروه نمی‌شوند." % (match.group(1), _esc(target, 40)))
        return True

    match = re.fullmatch(r"حذف نقش (\d+)", text)
    if match:
        _ensure()
        with connect() as db:
            cur = db.execute("DELETE FROM mgx_role_grants WHERE chat_id=? AND user_id=?", (chat_id, match.group(1)))
        _audit(chat_id, uid, "role_revoke", match.group(1))
        _send(bot, chat_id, "نقش حذف شد." if cur.rowcount else "برای این شناسه نقشی ثبت نشده است.")
        return True

    if text == "نقش‌ها":
        _ensure()
        with connect() as db:
            rows = db.execute("SELECT user_id,role FROM mgx_role_grants WHERE chat_id=? ORDER BY created_at DESC LIMIT 30", (chat_id,)).fetchall()
        labels = {"observer": "ناظر", "content": "محتوا", "security": "امنیت", "senior": "ارشد"}
        _send(bot, chat_id, "<b>نقش‌های داخلی گروه</b>\n" + ("\n".join("%s — %s" % (_esc(r["user_id"], 40), labels.get(r["role"], r["role"])) for r in rows) if rows else "نقشی ثبت نشده است."))
        return True

    if text == "پشتیبان‌گیری":
        snap_id = _snapshot(chat_id, uid)
        _audit(chat_id, uid, "settings_snapshot", "snapshot=%s" % snap_id)
        _send(bot, chat_id, "✅ نسخه پشتیبان تنظیمات گروه ساخته شد.\nشناسه نسخه: <code>#%s</code>\nاین نسخه شامل تنظیمات ربات برای همین گروه است، نه فایل کامل دیتابیس یا پیام‌های گروه." % snap_id)
        return True

    match = re.fullmatch(r"بازیابی پشتیبان\s+(\d+)", text)
    if match:
        _ensure()
        with connect() as db:
            row = db.execute("SELECT payload FROM mgx_snapshots WHERE id=? AND chat_id=?", (int(match.group(1)), chat_id)).fetchone()
        if not row:
            _send(bot, chat_id, "نسخه‌ای با این شناسه برای همین گروه پیدا نشد.")
            return True
        try:
            restored = json.loads(row["payload"])
            if not isinstance(restored, dict):
                raise ValueError("invalid snapshot")
            _set_settings(chat_id, restored)
            _audit(chat_id, uid, "settings_restore", "snapshot=%s" % match.group(1))
            _send(bot, chat_id, "✅ تنظیمات گروه از نسخه #%s بازیابی شد." % match.group(1))
        except Exception:
            log.exception("Settings restore failed")
            _send(bot, chat_id, "بازیابی انجام نشد؛ نسخه تغییر نکرد.")
        return True

    match = re.fullmatch(r"تیکت پاسخ\s+(\d+)\s*\|\s*(.+)", text, re.S)
    if match:
        _ensure()
        with connect() as db:
            row = db.execute("SELECT user_id,status FROM mgx_tickets WHERE id=?", (int(match.group(1)),)).fetchone()
            if row and row["status"] == "open":
                db.execute("UPDATE mgx_tickets SET updated_at=? WHERE id=?", (_iso(), int(match.group(1))))
        if not row or row["status"] != "open":
            _send(bot, chat_id, "تیکت باز معتبری پیدا نشد.")
        else:
            try:
                _send(bot, int(row["user_id"]), "🎧 <b>پاسخ پشتیبانی تیکت #%s</b>\n%s" % (match.group(1), _esc(match.group(2), 1200)))
                _send(bot, chat_id, "پاسخ برای صاحب تیکت ارسال شد.")
            except Exception:
                _send(bot, chat_id, "ارسال پاسخ انجام نشد؛ امکان پیام‌دادن به کاربر را بررسی کنید.")
        return True

    if text == "تیکت‌ها":
        _ensure()
        with connect() as db:
            rows = db.execute("SELECT id,user_id,subject,created_at FROM mgx_tickets WHERE status='open' ORDER BY id DESC LIMIT 20").fetchall()
        _send(bot, chat_id, "<b>🎧 تیکت‌های باز</b>\n" + ("\n".join("#%s | %s | %s" % (r["id"], _esc(r["user_id"], 30), _esc(r["subject"], 100)) for r in rows) if rows else "تیکت بازی وجود ندارد."))
        return True

    if text == "دستاوردها":
        _ensure()
        with connect() as db:
            row = db.execute("SELECT user_id,first_name,message_count FROM mg_group_members WHERE chat_id=? ORDER BY message_count DESC LIMIT 10", (chat_id,)).fetchall()
        lines = ["<b>🏅 دستاوردهای فعالیت گروه</b>"]
        with connect() as db:
            mission = db.execute("SELECT goal FROM mg_group_missions WHERE chat_id=?", (chat_id,)).fetchone()
        if mission:
            with connect() as db:
                current_total = int(db.execute("SELECT COALESCE(SUM(message_count),0) FROM mg_group_members WHERE chat_id=?", (chat_id,)).fetchone()[0] or 0)
            goal = int(mission["goal"])
            progress = min(100, int(current_total * 100 / max(1, goal)))
            lines.append("🎯 مأموریت جاری: %s پیام | پیشرفت ثبت‌شده: %s%%" % (goal, progress))
        for item in row:
            count = int(item["message_count"] or 0)
            badges = []
            if count >= 30: badges.append("گفت‌وگوگر")
            if count >= 100: badges.append("فعال")
            if count >= 500: badges.append("ستاره گروه")
            if badges:
                lines.append("%s — %s پیام | %s" % (_esc(item["first_name"], 40), count, "، ".join(badges)))
        _send(bot, chat_id, "\n".join(lines) if len(lines) > 1 else "هنوز دستاوردی ثبت نشده است. حداقل ۳۰ پیام ثبت‌شده لازم است.")
        return True

    match = re.fullmatch(r"مأموریت (۳۰|۱۰۰|۵۰۰)", text)
    if match:
        goal = int(_norm(match.group(1)))
        _ensure()
        with connect() as db:
            db.execute("INSERT OR REPLACE INTO mg_group_missions(chat_id,goal,created_by,created_at) VALUES(?,?,?,?)", (chat_id, goal, str(uid), _iso()))
        _send(bot, chat_id, "🎯 مأموریت گروه ثبت شد: اعضا برای نشان ویژه باید به %s پیام ثبت‌شده برسند. پیشرفت با فرمان «دستاوردها» قابل مشاهده است." % goal)
        return True

    match = re.fullmatch(r"اتوماسیون ثبت\s+(.+?)\s*\|\s*(.+)", text, re.S)
    if match:
        trigger, response = match.group(1).strip()[:80], match.group(2).strip()[:500]
        settings = _settings(chat_id)
        rules = settings.get("mgx_automations", [])
        if not isinstance(rules, list): rules = []
        rules = [r for r in rules if isinstance(r, dict) and _norm(r.get("trigger")) != _norm(trigger)]
        rules.append({"trigger": trigger, "response": response, "enabled": True})
        settings["mgx_automations"] = rules[:30]
        _set_settings(chat_id, settings)
        _audit(chat_id, uid, "automation_add", trigger)
        _send(bot, chat_id, "✅ پاسخ خودکار برای عبارت «%s» ثبت شد." % _esc(trigger, 80))
        return True

    if text == "اتوماسیون‌ها":
        rules = _settings(chat_id).get("mgx_automations", [])
        lines = ["<b>⚙️ اتوماسیون‌های گروه</b>"]
        lines.extend("• %s → %s" % (_esc(r.get("trigger"), 80), _esc(r.get("response"), 120)) for r in rules if isinstance(r, dict))
        _send(bot, chat_id, "\n".join(lines) if len(lines) > 1 else "اتوماسیونی ثبت نشده است.")
        return True

    if text == "حذف اتوماسیون‌ها":
        settings = _settings(chat_id)
        settings["mgx_automations"] = []
        _set_settings(chat_id, settings)
        _audit(chat_id, uid, "automation_clear")
        _send(bot, chat_id, "همه پاسخ‌های خودکار همین گروه حذف شدند.")
        return True

    match = re.fullmatch(r"اعتراض\s+(.+)", text, re.S)
    if match:
        _ensure()
        with connect() as db:
            cur = db.execute("INSERT INTO mgx_appeals(chat_id,user_id,body,created_at) VALUES(?,?,?,?)", (chat_id, str(uid), match.group(1)[:1000], _iso()))
        _send(bot, chat_id, "📨 اعتراض شما با شماره #%s برای مدیران ثبت شد." % cur.lastrowid)
        return True

    if text == "اعتراض‌ها":
        _ensure()
        with connect() as db:
            rows = db.execute("SELECT id,user_id,body FROM mgx_appeals WHERE chat_id=? AND status='pending' ORDER BY id DESC LIMIT 20", (chat_id,)).fetchall()
        _send(bot, chat_id, "<b>📨 اعتراض‌های باز</b>\n" + ("\n".join("#%s | %s\n%s" % (r["id"], _esc(r["user_id"], 30), _esc(r["body"], 150)) for r in rows) if rows else "اعتراض بازی وجود ندارد."))
        return True

    match = re.fullmatch(r"(تأیید اعتراض|تایید اعتراض|رد اعتراض)\s+(\d+)", text)
    if match:
        status = "approved" if match.group(1) != "رد اعتراض" else "rejected"
        _ensure()
        with connect() as db:
            cur = db.execute("UPDATE mgx_appeals SET status=?,reviewed_by=?,reviewed_at=? WHERE id=? AND chat_id=? AND status='pending'", (status, str(uid), _iso(), int(match.group(2)), chat_id))
        _audit(chat_id, uid, "appeal_" + status, match.group(2))
        _send(bot, chat_id, "نتیجه اعتراض ثبت شد." if cur.rowcount else "اعتراض بازی پیدا نشد.")
        return True

    match = re.fullmatch(r"برند گروه\s+(.+)", text, re.S)
    if match:
        settings = _settings(chat_id)
        settings["mgx_brand_name"] = match.group(1).strip()[:70]
        _set_settings(chat_id, settings)
        _audit(chat_id, uid, "brand_update", settings["mgx_brand_name"])
        _send(bot, chat_id, "🏷 نام برند اختصاصی گروه ذخیره شد: <b>%s</b>\nاین نام در گزارش‌های همین ماژول نمایش داده می‌شود و نام رسمی گروه بله را تغییر نمی‌دهد." % _esc(settings["mgx_brand_name"], 70))
        return True

    if text == "گزارش رویدادها":
        _ensure()
        with connect() as db:
            rows = db.execute("SELECT actor_id,action,detail,created_at FROM mgx_audit WHERE chat_id=? ORDER BY id DESC LIMIT 15", (chat_id,)).fetchall()
        _send(bot, chat_id, "<b>📜 گزارش رویدادهای مدیریتی</b>\n" + ("\n".join("%s | %s | %s" % (r["created_at"][:16], _esc(r["actor_id"], 24), _esc(r["action"] + " " + r["detail"], 100)) for r in rows) if rows else "رویدادی ثبت نشده است."))
        return True

    if text == "راهنمای ورود":
        settings = _settings(chat_id)
        settings["mgx_onboarding_enabled"] = not bool(settings.get("mgx_onboarding_enabled", True))
        _set_settings(chat_id, settings)
        _audit(chat_id, uid, "onboarding_toggle", str(settings["mgx_onboarding_enabled"]))
        _send(bot, chat_id, "راهنمای ورود اعضای جدید: <b>%s</b>\nاین گزینه پیام راهنمای قابل تنظیم را در خوشامدگویی‌های بعدی فعال/غیرفعال می‌کند." % ("روشن" if settings["mgx_onboarding_enabled"] else "خاموش"))
        return True

    if text == "سلامت پیشرفته":
        try:
            with connect() as db:
                integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
                tables = db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            _send(bot, chat_id, "🩺 <b>بررسی سلامت ذخیره‌سازی</b>\nSQLite: <b>%s</b>\nجدول‌های دیتابیس: <b>%s</b>\nزمان بررسی: <code>%s</code>" % (_esc(integrity, 80), tables, _iso()[:19]))
        except Exception:
            log.exception("Advanced health check failed")
            _send(bot, chat_id, "⚠️ بررسی سلامت کامل نشد؛ جزئیات در لاگ سرور ثبت شد.")
        return True

    if text == "داشبورد چندگروهی":
        if not _owner(sender):
            _send(bot, chat_id, "⛔ این گزارش فقط برای مالک اصلی ربات است.")
            return True
        with connect() as db:
            rows = db.execute("SELECT chat_id,title,access_until,trial_ends_at FROM groups ORDER BY title LIMIT 40").fetchall()
        lines = ["<b>🏢 داشبورد چندگروهی مالک</b>"]
        lines.extend("%s | %s | اعتبار: %s" % (_esc(r["title"] or "بدون نام", 60), _esc(r["chat_id"], 30), _esc((r["access_until"] or r["trial_ends_at"] or "ثبت‌نشده")[:10], 20)) for r in rows)
        _send(bot, chat_id, "\n".join(lines) if len(lines) > 1 else "هنوز گروهی ثبت نشده است.")
        return True

    return False


def _private_command(bot, message, text):
    chat_id = (message.get("chat") or {}).get("id")
    sender = message.get("from") or message.get("from_user") or {}
    uid = sender.get("id")
    close_match = re.fullmatch(r"بستن تیکت\s+(\d+)", text)
    if close_match:
        if not _owner(sender):
            _send(bot, chat_id, "⛔ بستن تیکت فقط برای مالک اصلی ربات مجاز است.")
            return True
        _ensure()
        with connect() as db:
            cur = db.execute("UPDATE mgx_tickets SET status='closed',updated_at=? WHERE id=? AND status='open'", (_iso(), int(close_match.group(1))))
        _send(bot, chat_id, "✅ تیکت #%s بسته شد." % close_match.group(1) if cur.rowcount else "تیکت باز معتبری با این شماره پیدا نشد.")
        return True
    response_match = re.fullmatch(r"تیکت پاسخ\s+(\d+)\s*\|\s*(.+)", text, re.S)
    if response_match:
        if not _owner(sender):
            _send(bot, chat_id, "⛔ پاسخ به تیکت فقط برای مالک اصلی ربات مجاز است.")
            return True
        _ensure()
        ticket_id = int(response_match.group(1))
        with connect() as db:
            row = db.execute("SELECT user_id,status FROM mgx_tickets WHERE id=?", (ticket_id,)).fetchone()
        if not row or row["status"] != "open":
            _send(bot, chat_id, "تیکت باز معتبری پیدا نشد.")
        else:
            try:
                _send(bot, int(row["user_id"]), "🎧 <b>پاسخ پشتیبانی تیکت #%s</b>\n%s" % (ticket_id, _esc(response_match.group(2), 1200)))
                with connect() as db:
                    db.execute("UPDATE mgx_tickets SET updated_at=? WHERE id=?", (_iso(), ticket_id))
                _send(bot, chat_id, "پاسخ برای صاحب تیکت ارسال شد.")
            except Exception:
                _send(bot, chat_id, "ارسال پاسخ انجام نشد؛ کاربر باید ابتدا گفت‌وگوی خصوصی با ربات را شروع کرده باشد.")
        return True
    if _dispatch_ticket(bot, chat_id, uid, text):
        return True
    if text == "داشبورد چندگروهی":
        if not _owner(sender):
            _send(bot, chat_id, "⛔ این گزارش فقط برای مالک اصلی ربات است.")
            return True
        with connect() as db:
            rows = db.execute("SELECT chat_id,title,access_until,trial_ends_at FROM groups ORDER BY title LIMIT 40").fetchall()
        lines = ["<b>🏢 داشبورد چندگروهی مالک</b>"]
        lines.extend("%s | %s | اعتبار: %s" % (_esc(r["title"] or "بدون نام", 60), _esc(r["chat_id"], 30), _esc((r["access_until"] or r["trial_ends_at"] or "ثبت‌نشده")[:10], 20)) for r in rows)
        _send(bot, chat_id, "\n".join(lines) if len(lines) > 1 else "هنوز گروهی ثبت نشده است.")
        return True
    if text == "تیکت‌ها":
        if not _owner(sender):
            _send(bot, chat_id, "⛔ فهرست تیکت‌ها فقط برای مالک اصلی ربات مجاز است.")
            return True
        _ensure()
        with connect() as db:
            rows = db.execute("SELECT id,user_id,subject,created_at FROM mgx_tickets WHERE status='open' ORDER BY id DESC LIMIT 20").fetchall()
        _send(bot, chat_id, "<b>🎧 تیکت‌های باز</b>\n" + ("\n".join("#%s | %s | %s" % (r["id"], _esc(r["user_id"], 30), _esc(r["subject"], 100)) for r in rows) if rows else "تیکت بازی وجود ندارد."))
        return True
    if text == "تیکت من":
        _ensure()
        with connect() as db:
            rows = db.execute("SELECT id,subject,status,created_at FROM mgx_tickets WHERE user_id=? ORDER BY id DESC LIMIT 10", (str(uid),)).fetchall()
        _send(bot, chat_id, "<b>تیکت‌های شما</b>\n" + ("\n".join("#%s | %s | %s" % (r["id"], _esc(r["subject"], 100), r["status"]) for r in rows) if rows else "تیکتی ثبت نکرده‌اید."))
        return True
    if text == "راهنمای پیشرفته":
        _send(bot, chat_id,
              "<b>راهنمای MASIH GUARD | ۱۵ بخش پیشرفته</b>\n"
              "بحران روشن/خاموش/وضعیت، گزارش مشکوک متن، صف بررسی، تأیید بررسی شماره، رد بررسی شماره، نقشه فعالیت، نقش ناظر/محتوا/امنیت/ارشد شناسه، حذف نقش شناسه، نقش‌ها، پشتیبان‌گیری، بازیابی پشتیبان شماره، تیکت موضوع، تیکت من، دستاوردها، مأموریت ۳۰/۱۰۰/۵۰۰، اتوماسیون ثبت عبارت | پاسخ، اتوماسیون‌ها، حذف اتوماسیون‌ها، اعتراض متن، اعتراض‌ها، تأیید اعتراض شماره، رد اعتراض شماره، برند گروه نام، گزارش رویدادها، راهنمای ورود، سلامت پیشرفته، داشبورد چندگروهی.")
        return True
    return False


def handle_advanced_suite_message(bot, message):
    """Route commands and safe keyword automations. Returns True when consumed."""
    text = _norm(message.get("text") or "")
    if not text:
        return False
    chat = message.get("chat") or {}
    sender = message.get("from") or message.get("from_user") or {}
    if chat.get("type") == "private":
        try:
            return _private_command(bot, message, text)
        except Exception:
            log.exception("Advanced suite private handler failed")
            _send(bot, chat.get("id"), "⚠️ انجام این درخواست ممکن نشد؛ جزئیات در گزارش فنی ثبت شد.")
            return True
    if chat.get("type") not in _GROUPS:
        return False

    # Member-facing ticket/appeal/report entry points.
    if text.startswith("تیکت "):
        _send(bot, chat.get("id"), "برای حفظ حریم خصوصی، تیکت را در گفت‌وگوی خصوصی ربات با فرمان «تیکت موضوع» ثبت کنید.")
        return True
    if text.startswith("اعتراض "):
        _ensure()
        with connect() as db:
            cur = db.execute("INSERT INTO mgx_appeals(chat_id,user_id,body,created_at) VALUES(?,?,?,?)", (str(chat["id"]), str(sender.get("id")), text[7:1007], _iso()))
        _send(bot, chat["id"], "📨 اعتراض شما با شماره #%s ثبت شد." % cur.lastrowid)
        return True
    if text.startswith("گزارش مشکوک ") or text.startswith("بررسی مشکوک "):
        _ensure()
        report_body = re.sub(r"^(?:گزارش مشکوک|بررسی مشکوک)\s+", "", text, count=1).strip()[:_MAX_TEXT]
        if len(report_body) < 3:
            _send(bot, chat["id"], "متن گزارش خیلی کوتاه است.")
            return True
        with connect() as db:
            cur = db.execute(
                "INSERT INTO mgx_review_queue(chat_id,reporter_id,body,created_at) VALUES(?,?,?,?)",
                (str(chat["id"]), str(sender.get("id")), report_body, _iso()),
            )
        _audit(chat["id"], sender.get("id"), "review_reported", "case=%s" % cur.lastrowid)
        _send(bot, chat["id"], "📝 گزارش شما برای بررسی مدیران ثبت شد. شماره پرونده: <code>#%s</code>" % cur.lastrowid)
        return True

    if text == "دستاوردها":
        _ensure()
        with connect() as db:
            rows = db.execute("SELECT user_id,first_name,message_count FROM mg_group_members WHERE chat_id=? ORDER BY message_count DESC LIMIT 10", (str(chat["id"]),)).fetchall()
            mission = db.execute("SELECT goal FROM mg_group_missions WHERE chat_id=?", (str(chat["id"]),)).fetchone()
            total = int(db.execute("SELECT COALESCE(SUM(message_count),0) FROM mg_group_members WHERE chat_id=?", (str(chat["id"]),)).fetchone()[0] or 0)
        lines = ["<b>🏅 دستاوردهای اعضای گروه</b>"]
        if mission:
            goal = int(mission["goal"])
            lines.append("🎯 مأموریت جاری: %s پیام | پیشرفت: %s%%" % (goal, min(100, int(total * 100 / max(1, goal)))))
        for item in rows:
            count = int(item["message_count"] or 0)
            badges = []
            if count >= 30: badges.append("گفت‌وگوگر")
            if count >= 100: badges.append("فعال")
            if count >= 500: badges.append("ستاره گروه")
            if badges:
                lines.append("%s — %s پیام | %s" % (_esc(item["first_name"], 40), count, "، ".join(badges)))
        _send(bot, chat["id"], "\n".join(lines) if len(lines) > (2 if mission else 1) else "هنوز دستاوردی ثبت نشده است؛ با فعالیت در گروه نشان دریافت می‌کنی.")
        return True

    # Trigger exact configured keyword replies without interpreting arbitrary text as commands.
    rules = _settings(chat["id"]).get("mgx_automations", [])
    normalized = _norm(text).casefold()
    for rule in rules if isinstance(rules, list) else []:
        if isinstance(rule, dict) and rule.get("enabled", True) and _norm(rule.get("trigger")).casefold() == normalized:
            try:
                _send(bot, chat["id"], _esc(rule.get("response"), 500))
            except Exception:
                log.exception("Automation reply failed")
            return True

    management_prefixes = (
        "نقش ", "حذف نقش ", "تأیید بررسی ", "تایید بررسی ", "رد بررسی ",
        "نقش ", "مأموریت ", "اتوماسیون ثبت ", "تیکت پاسخ ", "تأیید اعتراض ",
        "تایید اعتراض ", "رد اعتراض ", "برند گروه ", "بازیابی پشتیبان ",
    )
    management_exact = {
        "بحران", "بحران روشن", "بحران خاموش", "بحران وضعیت", "صف بررسی",
        "نقشه فعالیت", "فعالیت ساعتی", "نقش‌ها", "پشتیبان‌گیری", "تیکت‌ها",
        "دستاوردها", "اتوماسیون‌ها", "حذف اتوماسیون‌ها", "اعتراض‌ها",
        "گزارش رویدادها", "رفتار مشکوک", "راهنمای ورود", "سلامت پیشرفته", "داشبورد چندگروهی",
    }
    if text in management_exact or text.startswith(management_prefixes):
        try:
            if text == "داشبورد چندگروهی":
                if not _owner(sender):
                    _send(bot, chat["id"], "⛔ این گزارش فقط برای مالک اصلی ربات است.")
                    return True
                return _group_command(bot, message, text)
            return _group_command(bot, message, text)
        except Exception:
            log.exception("Advanced suite group command failed")
            _send(bot, chat["id"], "⚠️ عملیات انجام نشد؛ خطا در گزارش فنی ثبت شد و داده قبلی حفظ شد.")
            return True
    return False


def init_advanced_suite():
    _ensure()
