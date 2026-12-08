"""Persistent private support tickets for MASIH GUARD BALE."""
import html
import logging
import sqlite3
from datetime import datetime, timezone

from config import DB_PATH, OWNER_ID, OWNER_USERNAME, SUPPORT_USERNAME, SUPPORT_PROFILE_URL
from database import grant_access, grant_group_access

log = logging.getLogger("masih-guard-support")
CATEGORIES = {
    "vip": "👑 درخواست اشتراک ویژه",
    "feature": "⚙️ درخواست فعال‌سازی قابلیت",
    "bug": "🧰 گزارش مشکل",
    "other": "💬 سایر درخواست‌ها",
}

def _db():
    db = sqlite3.connect(str(DB_PATH), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    return db

def _now():
    return datetime.now(timezone.utc).isoformat()

def _ensure_support_tables():
    with _db() as db:
        names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('mg_support_drafts','mg_support_tickets')").fetchall()}
    if names != {'mg_support_drafts', 'mg_support_tickets'}:
        init_support()

def init_support():
    with _db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mg_support_drafts(
            user_id TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mg_support_tickets(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            category TEXT NOT NULL,
            body TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            owner_reply TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS mg_support_user ON mg_support_tickets(user_id,id);
        CREATE INDEX IF NOT EXISTS mg_support_status ON mg_support_tickets(status,id);
        """)

def _is_owner(actor):
    username = str(actor.get("username") or actor.get("user_name") or "").lstrip("@").casefold()
    return bool((OWNER_ID and str(actor.get("id")) == str(OWNER_ID)) or
                (OWNER_USERNAME and username == OWNER_USERNAME))

def _send(bot, chat_id, text, **kwargs):
    try:
        return bot.send_message(chat_id, text, parse_mode="HTML", **kwargs)
    except TypeError:
        return bot.send_message(chat_id, text, **kwargs)

def support_panel():
    body = (
        "🎧 <b>مرکز رسمی پشتیبانی | MASIH GUARD</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "از این بخش می‌توانید درخواست اشتراک ویژه، پیشنهاد قابلیت، گزارش اختلال یا سایر موضوعات را به‌صورت ثبت‌شده پیگیری کنید.\n\n"
        "<b>بسته‌های اشتراک ویژه گروه</b>\n"
        "• ۳۰ روزه: ۳۰٬۰۰۰ تومان\n"
        "• ۶۰ روزه: ۶۰٬۰۰۰ تومان\n"
        "• ۹۰ روزه: ۹۰٬۰۰۰ تومان\n\n"
        "در این نسخه، پرداخت اینترنتی خودکار فعال نیست. درخواست خرید پس از ثبت، توسط مالک بررسی و به‌صورت دستی فعال می‌شود؛ فعال‌سازی فقط پس از تأیید نهایی انجام خواهد شد.\n"
        "وضعیت درخواست‌ها و پاسخ پشتیبانی از همین بخش قابل پیگیری است.\n"
        f"شناسه پشتیبانی: <b>@{html.escape(SUPPORT_USERNAME)}</b>\n"
        "『 Masih Hackring 』"
    )
    keyboard = {"inline_keyboard": [
        [{"text": "👑 اشتراک ویژه", "callback_data": "sp:new:vip"},
         {"text": "⚙️ قابلیت تازه", "callback_data": "sp:new:feature"}],
        [{"text": "🧰 گزارش مشکل", "callback_data": "sp:new:bug"},
         {"text": "💬 موضوع دیگر", "callback_data": "sp:new:other"}],
        [{"text": "📨 پیگیری درخواست‌های من", "callback_data": "sp:mine"}],
        [{"text": "👨‍💻 ارتباط مستقیم با پشتیبانی", "url": SUPPORT_PROFILE_URL}],
        [{"text": "↩️ بازگشت", "callback_data": "mg:back"}],
    ]}
    return body, keyboard

def _ticket_summary(row):
    labels = {"open": "در صف بررسی", "in_review": "در دست بررسی",
              "answered": "پاسخ دریافت شده", "closed": "بسته‌شده"}
    return "• #{0} | {1} | {2}".format(
        row["id"], CATEGORIES.get(row["category"], row["category"]),
        labels.get(row["status"], row["status"])
    )

def handle_support_callback(bot, callback):
    data = str(callback.get("data") or "")
    if not data.startswith("sp:"):
        return False
    actor = callback.get("from") or callback.get("from_user") or callback.get("user") or {}
    uid = actor.get("id")
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id") or uid
    callback_id = callback.get("id") or callback.get("callback_id") or callback.get("callback_query_id")
    if callback_id:
        try:
            bot.answer_callback(callback_id)
        except Exception:
            log.debug("Support callback acknowledgement failed", exc_info=True)
    if uid is None or chat_id is None:
        return True
    init_support()
    parts = data.split(":")
    if len(parts) == 3 and parts[1] == "new" and parts[2] in CATEGORIES:
        if str(chat.get("type") or "private") != "private":
            _send(bot, chat_id, "برای ثبت درخواست پشتیبانی، ابتدا در گفت‌وگوی خصوصی ربات فرمان «شروع» را ارسال کنید.")
            return True
        with _db() as db:
            db.execute(
                "INSERT INTO mg_support_drafts(user_id,category,created_at) VALUES(?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET category=excluded.category,created_at=excluded.created_at",
                (str(uid), parts[2], _now())
            )
        _send(bot, chat_id,
              "✍️ نوع درخواست: <b>{}</b>\nحالا توضیحات درخواستت را در یک پیام بفرست.\n"
              "متن درخواست حداکثر ۴۰۰۰ نویسه باشد. برای انصراف، «لغو درخواست» را بفرست.".format(CATEGORIES[parts[2]]))
        return True
    if data == "sp:mine":
        with _db() as db:
            rows = db.execute(
                "SELECT id,category,status FROM mg_support_tickets WHERE user_id=? "
                "ORDER BY id DESC LIMIT 10", (str(uid),)
            ).fetchall()
        lines = [_ticket_summary(row) for row in rows] or ["هنوز درخواستی ثبت نکرده‌ای."]
        _send(bot, chat_id, "📨 <b>درخواست‌های ثبت‌شده شما</b>\n" + "\n".join(lines))
        return True
    if len(parts) == 3 and parts[1] in {"review", "close"} and parts[2].isdigit():
        if not _is_owner(actor):
            _send(bot, chat_id, "⛔ مدیریت درخواست‌های پشتیبانی فقط در اختیار مالک اصلی ربات است.")
            return True
        status = "in_review" if parts[1] == "review" else "closed"
        with _db() as db:
            cur = db.execute(
                "UPDATE mg_support_tickets SET status=?,updated_at=? WHERE id=? AND status!='closed'",
                (status, _now(), int(parts[2]))
            )
            row = db.execute("SELECT user_id FROM mg_support_tickets WHERE id=?",
                             (int(parts[2]),)).fetchone()
        if cur.rowcount and row:
            _send(bot, chat_id, "✅ وضعیت درخواست #{} به‌روزرسانی شد.".format(parts[2]))
            if status == "closed":
                _send(bot, row["user_id"], "درخواست پشتیبانی #{} بسته شد. برای پیگیری تازه، درخواست جدید ثبت کن.".format(parts[2]))
        else:
            _send(bot, chat_id, "درخواست پیدا نشد یا قبلاً بسته شده است.")
        return True
    return True

def handle_support_message(bot, message):
    chat = message.get("chat") or {}
    actor = message.get("from") or message.get("from_user") or {}
    uid, chat_id = actor.get("id"), chat.get("id")
    text = (message.get("text") or "").strip()
    if uid is None or chat_id is None or not text:
        return False
    _ensure_support_tables()
    is_owner = _is_owner(actor)

    if text in {"/support", "پشتیبانی", "مرکز پشتیبانی"}:
        body, keyboard = support_panel()
        _send(bot, chat_id, body, reply_markup=keyboard)
        return True

    if text.startswith("/supporttickets"):
        if not is_owner:
            _send(bot, chat_id, "⛔ فقط مالک ربات اجازه مشاهده صف پشتیبانی را دارد.")
            return True
        with _db() as db:
            rows = db.execute(
                "SELECT id,user_id,category,status FROM mg_support_tickets "
                "WHERE status IN ('open','in_review') ORDER BY id LIMIT 25"
            ).fetchall()
        if not rows:
            _send(bot, chat_id, "📭 درخواست باز و در انتظار بررسی وجود ندارد.")
        else:
            lines = [_ticket_summary(row) + " | کاربر " + str(row["user_id"]) for row in rows]
            _send(bot, chat_id, "📋 <b>صف پشتیبانی</b>\n" + "\n".join(lines))
        return True

    if text.startswith("/supportreply "):
        if not is_owner:
            _send(bot, chat_id, "⛔ فقط مالک ربات اجازه پاسخ‌گویی دارد.")
            return True
        parts = text.split(maxsplit=2)
        if len(parts) != 3 or not parts[1].isdigit():
            _send(bot, chat_id, "نمونه: «پاسخ به درخواست پشتیبانی شماره متن پاسخ»")
            return True
        with _db() as db:
            row = db.execute("SELECT user_id FROM mg_support_tickets WHERE id=?",
                             (int(parts[1]),)).fetchone()
            if row:
                db.execute(
                    "UPDATE mg_support_tickets SET status='answered',owner_reply=?,updated_at=? WHERE id=?",
                    (parts[2][:4000], _now(), int(parts[1]))
                )
        if not row:
            _send(bot, chat_id, "درخواست موردنظر پیدا نشد.")
            return True
        _send(bot, row["user_id"],
              "📩 <b>پاسخ پشتیبانی به درخواست #{}:</b>\n{}".format(
                  parts[1], html.escape(parts[2][:4000])))
        _send(bot, chat_id, "✅ پاسخ درخواست #{} ارسال شد.".format(parts[1]))
        return True

    if text.startswith("/supportclose "):
        if not is_owner:
            _send(bot, chat_id, "⛔ فقط مالک ربات اجازه بستن درخواست را دارد.")
            return True
        parts = text.split()
        if len(parts) != 2 or not parts[1].isdigit():
            _send(bot, chat_id, "نمونه: «بستن درخواست پشتیبانی شماره»")
            return True
        with _db() as db:
            row = db.execute("SELECT user_id FROM mg_support_tickets WHERE id=?",
                             (int(parts[1]),)).fetchone()
            if row:
                db.execute("UPDATE mg_support_tickets SET status='closed',updated_at=? WHERE id=?",
                           (_now(), int(parts[1])))
        if row:
            _send(bot, chat_id, "✅ درخواست بسته شد.")
            _send(bot, row["user_id"], "درخواست پشتیبانی #{} بسته شد.".format(parts[1]))
        else:
            _send(bot, chat_id, "درخواست پیدا نشد.")
        return True

    if text.startswith("/supportvip "):
        if not is_owner:
            _send(bot, chat_id, "⛔ فعال‌سازی اشتراک ویژه فقط در اختیار مالک اصلی ربات است.")
            return True
        parts = text.split()
        if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
            _send(bot, chat_id, "نمونه: «فعال‌سازی ویژه کاربر شماره روز»")
            return True
        with _db() as db:
            row = db.execute("SELECT user_id,status FROM mg_support_tickets WHERE id=?",
                             (int(parts[1]),)).fetchone()
        if not row or row["status"] == "closed":
            _send(bot, chat_id, "درخواست معتبر و بازی پیدا نشد.")
            return True
        try:
            until = grant_access(row["user_id"], int(parts[2]))
        except Exception:
            log.exception("VIP activation from support ticket failed")
            _send(bot, chat_id, "⚠️ فعال‌سازی انجام نشد؛ وضعیت حساب و گزارش خطا را بررسی کن.")
            return True
        with _db() as db:
            db.execute("UPDATE mg_support_tickets SET status='closed',updated_at=? WHERE id=?",
                       (_now(), int(parts[1])))
        _send(bot, chat_id, "✅ اشتراک ویژه کاربر برای {} روز فعال شد.".format(int(parts[2])))
        _send(bot, row["user_id"], "🎉 اشتراک ویژه شما برای {} روز فعال شد.".format(int(parts[2])))
        return True

    if text.startswith("/supportgroup "):
        if not is_owner:
            _send(bot, chat_id, "⛔ فقط مالک ربات اجازه تمدید گروه را دارد.")
            return True
        parts = text.split()
        if len(parts) != 4 or not all(p.isdigit() for p in parts[1:]):
            _send(bot, chat_id, "نمونه: «تمدید گروه از درخواست پشتیبانی شماره شناسه‌گروه روز»")
            return True
        with _db() as db:
            row = db.execute("SELECT user_id,status FROM mg_support_tickets WHERE id=?",
                             (int(parts[1]),)).fetchone()
        if not row or row["status"] == "closed":
            _send(bot, chat_id, "درخواست معتبر و بازی پیدا نشد.")
            return True
        try:
            until = grant_group_access(parts[2], int(parts[3]))
        except Exception:
            log.exception("Group VIP activation from support ticket failed")
            _send(bot, chat_id, "⚠️ گروه ثبت نشده یا فعال‌سازی ناموفق بود.")
            return True
        with _db() as db:
            db.execute("UPDATE mg_support_tickets SET status='closed',updated_at=? WHERE id=?",
                       (_now(), int(parts[1])))
        _send(bot, chat_id, "✅ دسترسی گروه برای {} روز تمدید شد.".format(int(parts[3])))
        _send(bot, row["user_id"], "🎉 دسترسی گروه شما برای {} روز تمدید شد.".format(int(parts[3])))
        return True

    if chat.get("type") not in {"private", None}:
        return False

    with _db() as db:
        draft = db.execute("SELECT category FROM mg_support_drafts WHERE user_id=?",
                           (str(uid),)).fetchone()
    if not draft:
        return False
    if text.casefold() in {"لغو درخواست", "cancel", "/cancel"}:
        with _db() as db:
            db.execute("DELETE FROM mg_support_drafts WHERE user_id=?", (str(uid),))
        _send(bot, chat_id, "درخواست پشتیبانی لغو شد.")
        return True
    if text.startswith("/") and not text.startswith("//"):
        _send(bot, chat_id, "ابتدا توضیحات درخواست را بفرست یا «لغو درخواست» را انتخاب کن.")
        return True
    body = text[:4000]
    with _db() as db:
        cur = db.execute(
            "INSERT INTO mg_support_tickets(user_id,category,body,status,created_at,updated_at) "
            "VALUES(?,?,?,'open',?,?)",
            (str(uid), draft["category"], body, _now(), _now())
        )
        ticket_id = cur.lastrowid
        db.execute("DELETE FROM mg_support_drafts WHERE user_id=?", (str(uid),))
    _send(bot, chat_id,
          "✅ درخواستت با شماره <b>#{}</b> ثبت شد. نتیجه از همین ربات اطلاع داده می‌شود.".format(ticket_id))
    if OWNER_ID:
        owner_keyboard = {"inline_keyboard": [[
            {"text": "🔎 بررسی", "callback_data": "sp:review:{}".format(ticket_id)},
            {"text": "🔒 بستن", "callback_data": "sp:close:{}".format(ticket_id)}
        ]]}
        try:
            _send(bot, OWNER_ID,
                  "📨 <b>درخواست جدید پشتیبانی #{}</b>\nکاربر: <code>{}</code>\nنوع: {}\n\n{}".format(
                      ticket_id, html.escape(str(uid)),
                      CATEGORIES.get(draft["category"], draft["category"]),
                      html.escape(body)),
                  reply_markup=owner_keyboard)
        except Exception:
            log.exception("Could not notify owner about support ticket")
    else:
        log.warning("Support ticket #%s saved but BALE_OWNER_ID is not configured for notification", ticket_id)
    return True
