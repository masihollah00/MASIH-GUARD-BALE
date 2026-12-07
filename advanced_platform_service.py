"""Integrated eight-domain feature pack for MASIH GUARD.

All records are tenant-scoped by chat_id. This module adds read-only risk
signals, member dossiers, two-person approval records, activity challenges,
safe keyword automation, group game analytics, owner CRM reports and
settings snapshots. It does not execute wagering or destructive actions.
"""
import html
import json
import logging
import re
from datetime import datetime, timedelta, timezone

from config import OWNER_ID, OWNER_USERNAME
from database import connect, get_group_settings, set_group_settings
from moderation_service import is_group_admin

log = logging.getLogger("masih-guard-platform")
GROUP_TYPES = {"group", "supergroup"}
_READY = False


def _now():
    return datetime.now(timezone.utc)


def _stamp():
    return _now().isoformat()


def _norm(value):
    table = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يكي", "01234567890123456789یکی")
    return " ".join(str(value or "").translate(table).split()).strip()


def _esc(value, limit=300):
    return html.escape(str(value or "")[:limit])


def _send(bot, chat_id, body):
    bot.send_message(chat_id, body, parse_mode="HTML")


def _owner(actor):
    username = str(actor.get("username") or actor.get("user_name") or "").lstrip("@").casefold()
    return bool((OWNER_ID and str(actor.get("id")) == str(OWNER_ID)) or
                (OWNER_USERNAME and username == str(OWNER_USERNAME).lstrip("@").casefold()))


def _ensure():
    global _READY
    if _READY:
        return
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mg_group_members(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL, first_name TEXT NOT NULL DEFAULT '',
            username TEXT NOT NULL DEFAULT '', joined_at TEXT, last_seen TEXT NOT NULL,
            message_count INTEGER NOT NULL DEFAULT 0, last_xp_at TEXT,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS mgx_review_queue(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            reporter_id TEXT NOT NULL, body TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL,
            reviewed_by TEXT, reviewed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS mgp_approvals(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            requested_by TEXT NOT NULL, description TEXT NOT NULL,
            approved_by TEXT, status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL, reviewed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_mgp_approvals ON mgp_approvals(chat_id,status,id);
        CREATE TABLE IF NOT EXISTS mgp_challenges(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            title TEXT NOT NULL, goal INTEGER NOT NULL,
            baseline INTEGER NOT NULL DEFAULT 0, created_by TEXT NOT NULL,
            created_at TEXT NOT NULL, ends_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active'
        );
        CREATE INDEX IF NOT EXISTS idx_mgp_challenges ON mgp_challenges(chat_id,status,id);
        CREATE TABLE IF NOT EXISTS mgp_automations(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            trigger_text TEXT NOT NULL, response_text TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1, created_by TEXT NOT NULL,
            created_at TEXT NOT NULL, UNIQUE(chat_id,trigger_text)
        );
        CREATE TABLE IF NOT EXISTS mgp_snapshots(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            actor_id TEXT NOT NULL, settings_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """)
    _READY = True


def _group(message):
    chat = message.get("chat") or {}
    return chat if chat.get("type") in GROUP_TYPES else None


def _admin(bot, chat, actor):
    if _owner(actor):
        return True
    uid = actor.get("id")
    if uid is None:
        return False
    try:
        return is_group_admin(bot, chat, uid) is True
    except Exception:
        log.exception("Group admin check failed")
        return False


def _require_admin(bot, message):
    chat = _group(message)
    actor = message.get("from") or message.get("from_user") or {}
    if not chat:
        _send(bot, (message.get("chat") or {}).get("id"), "این فرمان باید داخل گروه اجرا شود.")
        return None
    if not _admin(bot, chat.get("id"), actor):
        _send(bot, chat.get("id"), "⛔ این عملیات فقط برای مدیر تأییدشده همین گروه مجاز است.")
        return None
    return chat


def _member_id(message, explicit=""):
    explicit = str(explicit or "").strip()
    if explicit.isdigit():
        return explicit
    reply = message.get("reply_to_message") or {}
    sender = reply.get("from") or reply.get("from_user") or {}
    value = sender.get("id")
    return str(value) if value is not None else ""


def _risk_report(chat_id, user_id):
    _ensure()
    with connect() as db:
        reports = db.execute(
            "SELECT COUNT(*) FROM mgx_review_queue WHERE chat_id=? AND reporter_id=?",
            (str(chat_id), str(user_id)),
        ).fetchone()[0]
        audit_count = db.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE actor_id=? AND action='content_moderation' AND detail LIKE ?",
            (str(user_id), "%chat_id=" + str(chat_id) + ";%"),
        ).fetchone()[0]
        warnings = 0
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mg_group_warnings'").fetchone():
            cols = {r[1] for r in db.execute("PRAGMA table_info(mg_group_warnings)")}
            if {"chat_id", "user_id"}.issubset(cols):
                warnings = db.execute(
                    "SELECT COUNT(*) FROM mg_group_warnings WHERE chat_id=? AND user_id=?",
                    (str(chat_id), str(user_id)),
                ).fetchone()[0]
    # Reports are submitted by this user, not necessarily against them; they
    # are shown separately and do not inflate risk. Risk is based on logged
    # moderation/warning events only.
    score = min(100, int(audit_count) * 12 + int(warnings) * 20)
    level = "پایین" if score < 25 else ("متوسط" if score < 60 else "نیازمند بازبینی")
    return score, level, int(audit_count), int(warnings), int(reports)


def _member_card(chat_id, user_id):
    with connect() as db:
        row = db.execute(
            "SELECT first_name,username,message_count,joined_at,last_seen FROM mg_group_members WHERE chat_id=? AND user_id=?",
            (str(chat_id), str(user_id)),
        ).fetchone()
    if not row:
        return "برای این عضو هنوز سابقه‌ای در داده‌های ربات ثبت نشده است."
    count = int(row["message_count"] or 0)
    score, level, incidents, warnings, reports = _risk_report(chat_id, user_id)
    name = row["first_name"] or row["username"] or user_id
    return (
        "👤 <b>پرونده عضو</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"نام: <b>{_esc(name, 70)}</b>\nشناسه: <code>{_esc(user_id, 40)}</code>\n"
        f"پیام‌های معتبر ثبت‌شده: <b>{count}</b> | سطح فعالیت: <b>{count // 30}</b>\n"
        f"تاریخ مشاهده آخر: <code>{_esc(row['last_seen'] or 'نامشخص', 32)}</code>\n"
        f"امتیاز ریسک ثبت‌شده: <b>{score}/۱۰۰</b> ({level})\n"
        f"رویدادهای فیلتر ثبت‌شده: {incidents} | اخطارهای ثبت‌شده: {warnings}\n"
        "گزارش‌های ارسالی عضو: %s\n\n"
        "این امتیاز فقط شاخص کمکی بر اساس داده‌های ربات است و اثبات تخلف نیست."
    ) % reports


def _group_total(chat_id):
    with connect() as db:
        row = db.execute(
            "SELECT COALESCE(SUM(message_count),0) FROM mg_group_members WHERE chat_id=?",
            (str(chat_id),),
        ).fetchone()
    return int(row[0] or 0)


def _challenge_status(chat_id):
    _ensure()
    with connect() as db:
        row = db.execute(
            "SELECT * FROM mgp_challenges WHERE chat_id=? AND status='active' ORDER BY id DESC LIMIT 1",
            (str(chat_id),),
        ).fetchone()
    if not row:
        return "🎯 در حال حاضر مأموریت گروهی فعالی وجود ندارد."
    try:
        ends = datetime.fromisoformat(row["ends_at"])
    except ValueError:
        ends = _now()
    progress = max(0, _group_total(chat_id) - int(row["baseline"]))
    done = progress >= int(row["goal"])
    if done or ends <= _now():
        with connect() as db:
            db.execute("UPDATE mgp_challenges SET status=? WHERE id=? AND status='active'",
                       ("completed" if done else "expired", row["id"]))
        state = "تکمیل شد" if done else "مهلت پایان یافت"
    else:
        state = "در حال اجرا"
    percent = min(100, int(progress * 100 / max(1, int(row["goal"]))))
    return (
        f"🎯 <b>مأموریت گروهی #{row['id']}</b>\nعنوان: <b>{_esc(row['title'], 80)}</b>\n"
        f"پیشرفت: <b>{progress}/{row['goal']}</b> ({percent}٪)\n"
        f"وضعیت: <b>{state}</b>\nپایان: <code>{_esc(row['ends_at'][:16], 24)}</code>\n"
        "این مأموریت فقط برای مشارکت گروهی است و جایزه نقدی یا شرط‌بندی ندارد."
    )


def _game_report(chat_id):
    _ensure()
    try:
        with connect() as db:
            rows = db.execute(
                "SELECT game,COUNT(*) AS matches FROM mg_game_matches WHERE chat_id=? GROUP BY game ORDER BY matches DESC",
                (str(chat_id),),
            ).fetchall()
            total = db.execute(
                "SELECT COUNT(*) FROM mg_game_matches WHERE chat_id=?", (str(chat_id),)
            ).fetchone()[0]
        if not rows:
            return "🎮 هنوز نتیجه‌ای از بازی‌های این گروه ثبت نشده است."
        labels = {
            "chess":"شطرنج", "battleship":"نبرد دریایی", "ludo":"لودو",
            "snakes":"مار و پله", "hokm":"حکم", "mafia":"مافیا",
            "panto":"پانتومیم", "family":"اسم‌وفامیل", "draw":"نقاشی گروهی",
            "mines":"میدان مین",
        }
        lines = ["🎮 <b>گزارش بازی‌های همین گروه</b>", f"مسابقات ثبت‌شده: <b>{int(total)}</b>"]
        lines.extend("• %s: %s مسابقه" % (_esc(labels.get(r["game"], r["game"]), 40), int(r["matches"])) for r in rows)
        return "\n".join(lines)
    except Exception:
        log.exception("Game report unavailable")
        return "آمار بازی‌های گروه فعلاً در دسترس نیست؛ پس از ثبت مسابقه دوباره امتحان کنید."


def _owner_report(bot, chat_id):
    with connect() as db:
        groups = db.execute("SELECT chat_id,title,access_until,trial_ends_at FROM groups ORDER BY title LIMIT 30").fetchall()
        users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    lines = ["🏢 <b>گزارش مشتریان و گروه‌ها</b>", f"حساب‌های ثبت‌شده: <b>{int(users)}</b>",
             f"گروه‌های ثبت‌شده (حداکثر ۳۰ مورد): <b>{len(groups)}</b>", ""]
    for row in groups:
        until = row["access_until"] or row["trial_ends_at"] or "ثبت‌نشده"
        lines.append("• %s | <code>%s</code> | اعتبار: %s" %
                     (_esc(row["title"] or "بدون نام", 45), _esc(row["chat_id"], 32), _esc(str(until)[:10], 16)))
    _send(bot, chat_id, "\n".join(lines))


def handle_message(bot, message):
    text = _norm(message.get("text") or "")
    if not text:
        return False
    chat = message.get("chat") or {}
    actor = message.get("from") or message.get("from_user") or {}
    chat_id = chat.get("id")
    if chat_id is None:
        return False
    _ensure()

    if text in {"راهنمای جامع", "راهنمای هشت‌بخش"}:
        _send(bot, chat_id,
              "<b>🛡 راهنمای قابلیت‌های پیشرفته MASIH GUARD</b>\\n━━━━━━━━━━━━━━━━━━\\n"
              "<b>امنیت:</b> بحران روشن/خاموش، رفتار مشکوک، ریسک عضو شناسه، صف بررسی، گزارش مشکوک متن\\n"
              "<b>اعضا:</b> پرونده من، پرونده عضو شناسه یا ریپلای، دستاوردها، اعتراض متن\\n"
              "<b>مدیریت:</b> گزارش جامع مدیران، نقش‌ها، تأیید دومرحله‌ای شرح، تأیید مرحله دوم شماره، درخواست‌های تأیید\\n"
              "<b>رشد:</b> لیگ گروهی، مأموریت گروهی، مأموریت جدید عنوان | هدف | ساعت\\n"
              "<b>اتوماسیون:</b> قانون پیام عبارت | پاسخ، قوانین پیام، حذف قانون پیام شماره\\n"
              "<b>بازی‌ها:</b> مسابقات گروهی، رتبه بازی، آمار بازی، پروفایل بازی\\n"
              "<b>اشتراک و مشتریان:</b> گزارش مشتریان پیشرفته، گزارش اشتراک گروه‌ها (فقط مالک)\\n"
              "<b>سازمانی:</b> پشتیبان گروه، نسخه‌های پشتیبان گروه، بازیابی پشتیبان گروه شماره\\n\n"
              "فرمان‌های حساس فقط پس از تأیید نقش مدیر اجرا می‌شوند. مأموریت‌ها و لیگ‌ها بدون شرط‌بندی و جایزه نقدی هستند.")
        return True

    # Owner CRM / subscription operations (read-only).
    if chat.get("type") == "private" and text in {"گزارش مشتریان پیشرفته", "گزارش اشتراک گروه‌ها"}:
        if not _owner(actor):
            _send(bot, chat_id, "⛔ این گزارش فقط برای مالک اصلی ربات است.")
        else:
            _owner_report(bot, chat_id)
        return True

    if chat.get("type") in GROUP_TYPES:
        # Exact safe automations are available to all members after admin setup.
        with connect() as db:
            rule = db.execute(
                "SELECT response_text FROM mgp_automations WHERE chat_id=? AND enabled=1 AND trigger_text=? LIMIT 1",
                (str(chat_id), text.casefold()),
            ).fetchone()
        if rule:
            _send(bot, chat_id, _esc(rule["response_text"], 700))
            return True

        if text in {"پرونده من", "پروفایل من"}:
            _send(bot, chat_id, _member_card(chat_id, actor.get("id")))
            return True
        if text.startswith("پرونده عضو ") or text == "پرونده عضو":
            if not _require_admin(bot, message):
                return True
            target = _member_id(message, text[len("پرونده عضو "):] if text != "پرونده عضو" else "")
            if not target:
                _send(bot, chat_id, "روی پیام عضو ریپلای کن یا شناسه را بنویس: پرونده عضو ۱۲۳۴۵")
            else:
                _send(bot, chat_id, _member_card(chat_id, target))
            return True
        if text.startswith("ریسک عضو "):
            if not _require_admin(bot, message):
                return True
            target = _member_id(message, text[len("ریسک عضو "):])
            if not target:
                _send(bot, chat_id, "شناسه عضو را وارد کن یا روی پیام او ریپلای کن.")
            else:
                score, level, events, warnings, reports = _risk_report(chat_id, target)
                _send(bot, chat_id,
                      f"🛡 <b>شاخص بازبینی عضو</b>\nشناسه: <code>{_esc(target,40)}</code>\n"
                      f"امتیاز: <b>{score}/۱۰۰</b> | سطح: <b>{level}</b>\n"
                      f"رویدادهای فیلتر: {events} | اخطارهای ثبت‌شده: {warnings}\n"
                      "این شاخص خودکار حکم تخلف صادر نمی‌کند؛ تصمیم نهایی با بررسی مدیر است.")
            return True

        if text == "گزارش جامع مدیران":
            if not _require_admin(bot, message):
                return True
            with connect() as db:
                rows = db.execute(
                    "SELECT actor_id,COUNT(*) AS n FROM audit_logs WHERE action IN ('group_security_preset','content_moderation') AND detail LIKE ? GROUP BY actor_id ORDER BY n DESC LIMIT 10",
                    ("%chat_id=" + str(chat_id) + ";%",),
                ).fetchall()
            lines = ["🧑‍💼 <b>گزارش رویدادهای مدیریتی و امنیتی</b>"]
            lines.extend("• شناسه <code>%s</code>: %s رویداد" % (_esc(r["actor_id"], 35), int(r["n"])) for r in rows)
            _send(bot, chat_id, "\n".join(lines) if len(lines) > 1 else "هنوز رویداد مدیریتی قابل جمع‌بندی ثبت نشده است.")
            return True

        if text == "لیگ گروهی":
            with connect() as db:
                rows = db.execute(
                    "SELECT first_name,message_count FROM mg_group_members WHERE chat_id=? ORDER BY message_count DESC,user_id LIMIT 10",
                    (str(chat_id),),
                ).fetchall()
            lines = ["🏆 <b>لیگ فعالیت همین گروه</b>", "رتبه‌بندی بر اساس پیام‌های یکتای ثبت‌شده از زمان نصب ربات:"]
            lines.extend("%s. %s — %s پیام" % (i, _esc(r["first_name"] or "عضو", 45), int(r["message_count"] or 0))
                         for i, r in enumerate(rows, 1))
            _send(bot, chat_id, "\n".join(lines) if rows else "هنوز داده‌ای ثبت نشده است.")
            return True

        if text == "مسابقات گروهی":
            _send(bot, chat_id, _game_report(chat_id))
            return True

        if text == "مأموریت گروهی":
            _send(bot, chat_id, _challenge_status(chat_id))
            return True

        if text.startswith("مأموریت جدید "):
            if not _require_admin(bot, message):
                return True
            match = re.fullmatch(r"مأموریت جدید\s+(.+?)\s*\|\s*(\d{1,7})\s*\|\s*(\d{1,3})", text)
            if not match:
                _send(bot, chat_id, "قالب: مأموریت جدید عنوان | تعداد پیام هدف | مهلت به ساعت")
                return True
            title, goal, hours = match.group(1).strip()[:80], int(match.group(2)), int(match.group(3))
            if not 10 <= goal <= 100000 or not 1 <= hours <= 168:
                _send(bot, chat_id, "هدف باید بین ۱۰ تا ۱۰۰۰۰۰ پیام و مهلت بین ۱ تا ۱۶۸ ساعت باشد.")
                return True
            baseline = _group_total(chat_id)
            with connect() as db:
                db.execute("UPDATE mgp_challenges SET status='replaced' WHERE chat_id=? AND status='active'", (str(chat_id),))
                cur = db.execute(
                    "INSERT INTO mgp_challenges(chat_id,title,goal,baseline,created_by,created_at,ends_at) VALUES(?,?,?,?,?,?,?)",
                    (str(chat_id), title, goal, baseline, str(actor.get("id")), _stamp(),
                     (_now() + timedelta(hours=hours)).isoformat()),
                )
            _send(bot, chat_id, "🎯 مأموریت گروهی #%s ثبت شد.\n%s\nبرای مشاهده پیشرفت: مأموریت گروهی" % (cur.lastrowid, _esc(title, 80)))
            return True

        if text.startswith("تأیید دومرحله‌ای ") or text.startswith("تایید دومرحله‌ای "):
            if not _require_admin(bot, message):
                return True
            description = re.sub(r"^(?:تأیید|تایید) دومرحله‌ای\s+", "", text).strip()[:300]
            if len(description) < 5:
                _send(bot, chat_id, "شرح درخواست حداقل ۵ نویسه باشد.")
                return True
            with connect() as db:
                cur = db.execute(
                    "INSERT INTO mgp_approvals(chat_id,requested_by,description,created_at) VALUES(?,?,?,?)",
                    (str(chat_id), str(actor.get("id")), description, _stamp()),
                )
            _send(bot, chat_id, "🔐 درخواست تأیید دومرحله‌ای #%s ثبت شد. مدیر دیگری می‌تواند با «تأیید مرحله دوم %s» آن را تأیید کند. این ثبت، به‌تنهایی عملیاتی روی اعضا انجام نمی‌دهد." % (cur.lastrowid, cur.lastrowid))
            return True

        if text.startswith("تأیید مرحله دوم ") or text.startswith("تایید مرحله دوم "):
            if not _require_admin(bot, message):
                return True
            match = re.search(r"(\d+)$", text)
            request_id = int(match.group(1)) if match else 0
            with connect() as db:
                row = db.execute("SELECT requested_by,status FROM mgp_approvals WHERE id=? AND chat_id=?", (request_id, str(chat_id))).fetchone()
                if not row or row["status"] != "pending":
                    changed = 0
                elif str(row["requested_by"]) == str(actor.get("id")):
                    changed = 0
                else:
                    cur = db.execute(
                        "UPDATE mgp_approvals SET status='approved',approved_by=?,reviewed_at=? WHERE id=? AND chat_id=? AND status='pending'",
                        (str(actor.get("id")), _stamp(), request_id, str(chat_id)),
                    )
                    changed = cur.rowcount
            _send(bot, chat_id, "✅ تأیید مدیر دوم ثبت شد." if changed else "درخواست باز پیدا نشد یا تأییدکننده باید مدیر دیگری باشد.")
            return True

        if text == "درخواست‌های تأیید":
            if not _require_admin(bot, message):
                return True
            with connect() as db:
                rows = db.execute("SELECT id,requested_by,description,created_at FROM mgp_approvals WHERE chat_id=? AND status='pending' ORDER BY id DESC LIMIT 15", (str(chat_id),)).fetchall()
            lines = ["🔐 <b>درخواست‌های منتظر تأیید دوم</b>"]
            lines.extend("#%s | درخواست‌دهنده %s\n%s" % (r["id"], _esc(r["requested_by"], 30), _esc(r["description"], 180)) for r in rows)
            _send(bot, chat_id, "\n\n".join(lines) if rows else "درخواست معلقی وجود ندارد.")
            return True

        if text.startswith("قانون پیام "):
            if not _require_admin(bot, message):
                return True
            raw = text[len("قانون پیام "):]
            if "|" not in raw:
                _send(bot, chat_id, "قالب: قانون پیام عبارت دقیق | پاسخ ربات")
                return True
            trigger, response = (part.strip() for part in raw.split("|", 1))
            if not 2 <= len(trigger) <= 80 or not 1 <= len(response) <= 500:
                _send(bot, chat_id, "عبارت باید ۲ تا ۸۰ و پاسخ ۱ تا ۵۰۰ نویسه باشد.")
                return True
            with connect() as db:
                db.execute(
                    "INSERT INTO mgp_automations(chat_id,trigger_text,response_text,created_by,created_at) VALUES(?,?,?,?,?) ON CONFLICT(chat_id,trigger_text) DO UPDATE SET response_text=excluded.response_text,enabled=1,created_by=excluded.created_by,created_at=excluded.created_at",
                    (str(chat_id), trigger.casefold(), response, str(actor.get("id")), _stamp()),
                )
            _send(bot, chat_id, "✅ قانون پاسخ دقیق ثبت شد. این قانون فقط با تطابق کامل عبارت اجرا می‌شود.")
            return True

        if text == "قوانین پیام":
            if not _require_admin(bot, message):
                return True
            with connect() as db:
                rows = db.execute("SELECT id,trigger_text,response_text FROM mgp_automations WHERE chat_id=? AND enabled=1 ORDER BY id DESC LIMIT 30", (str(chat_id),)).fetchall()
            _send(bot, chat_id, "<b>قوانین پاسخ خودکار</b>\n" + ("\n".join("#%s | %s → %s" % (r["id"], _esc(r["trigger_text"], 70), _esc(r["response_text"], 100)) for r in rows) if rows else "قانونی ثبت نشده است."))
            return True

        if text.startswith("حذف قانون پیام "):
            if not _require_admin(bot, message):
                return True
            raw_id = text[len("حذف قانون پیام "):].strip()
            if not raw_id.isdigit():
                _send(bot, chat_id, "شناسه قانون را وارد کن.")
                return True
            with connect() as db:
                cur = db.execute("DELETE FROM mgp_automations WHERE chat_id=? AND id=?", (str(chat_id), int(raw_id)))
            _send(bot, chat_id, "قانون حذف شد." if cur.rowcount else "قانونی با این شناسه پیدا نشد.")
            return True

        if text == "پشتیبان گروه":
            if not _require_admin(bot, message):
                return True
            settings = get_group_settings(chat_id)
            if not isinstance(settings, dict):
                settings = {}
            payload = json.dumps(settings, ensure_ascii=False, sort_keys=True)
            with connect() as db:
                cur = db.execute(
                    "INSERT INTO mgp_snapshots(chat_id,actor_id,settings_json,created_at) VALUES(?,?,?,?)",
                    (str(chat_id), str(actor.get("id")), payload, _stamp()),
                )
            _send(bot, chat_id, "💾 نسخه پشتیبان تنظیمات این گروه با شماره #%s ذخیره شد.\nاین نسخه شامل تنظیمات ربات است، نه پیام‌ها یا فهرست کامل اعضای بله." % cur.lastrowid)
            return True

        if text == "نسخه‌های پشتیبان گروه":
            if not _require_admin(bot, message):
                return True
            with connect() as db:
                rows = db.execute("SELECT id,actor_id,created_at FROM mgp_snapshots WHERE chat_id=? ORDER BY id DESC LIMIT 10", (str(chat_id),)).fetchall()
            _send(bot, chat_id, "<b>نسخه‌های پشتیبان</b>\n" + ("\n".join("#%s | مدیر %s | %s" % (r["id"], _esc(r["actor_id"], 30), _esc(r["created_at"][:16], 25)) for r in rows) if rows else "نسخه‌ای ذخیره نشده است."))
            return True

        if text.startswith("بازیابی پشتیبان گروه "):
            if not _require_admin(bot, message):
                return True
            raw_id = text[len("بازیابی پشتیبان گروه "):].strip()
            if not raw_id.isdigit():
                _send(bot, chat_id, "قالب: بازیابی پشتیبان گروه شماره")
                return True
            with connect() as db:
                row = db.execute("SELECT settings_json FROM mgp_snapshots WHERE id=? AND chat_id=?", (int(raw_id), str(chat_id))).fetchone()
            if not row:
                _send(bot, chat_id, "نسخه‌ای با این شماره برای همین گروه وجود ندارد.")
                return True
            try:
                restored = json.loads(row["settings_json"])
                if not isinstance(restored, dict):
                    raise ValueError("invalid settings")
                set_group_settings(chat_id, restored)
                _send(bot, chat_id, "✅ تنظیمات نسخه #%s بازیابی شد. برای بازگشت، قبل از تغییرات بعدی یک پشتیبان تازه بگیر." % raw_id)
            except Exception:
                log.exception("Group settings restore failed")
                _send(bot, chat_id, "⚠️ بازیابی انجام نشد؛ تنظیمات قبلی حفظ شدند.")
            return True

    return False
