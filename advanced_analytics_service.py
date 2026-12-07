"""Advanced group intelligence: real rolling trends, member activity and admin notes."""
import html
import logging
from datetime import datetime, timedelta, timezone

from database import connect
from moderation_service import is_group_admin

log = logging.getLogger("masih-guard-advanced-analytics")
_GROUPS = {"group", "supergroup"}
_READY = False


def _ensure():
    global _READY
    if _READY:
        return
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mgp_admin_notes(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL, actor_id TEXT NOT NULL,
            note TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_mgp_admin_notes
            ON mgp_admin_notes(chat_id,id);
        CREATE INDEX IF NOT EXISTS idx_mg_group_events_user_time
            ON mg_group_message_events(chat_id,user_id,event_at);
        """)
    _READY = True


def _norm(value):
    table = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يكي", "01234567890123456789یکی")
    return " ".join(str(value or "").translate(table).split()).strip()


def _send(bot, chat_id, body):
    bot.send_message(chat_id, body, parse_mode="HTML")


def _esc(value, limit=120):
    return html.escape(str(value or "")[:limit])


def _is_admin(bot, chat, sender):
    uid = sender.get("id")
    if uid is None:
        return False
    try:
        return is_group_admin(bot, chat.get("id"), uid) is True
    except Exception:
        log.exception("Advanced analytics admin check failed")
        return False


def _period_counts(chat_id, start, end):
    with connect() as db:
        row = db.execute(
            """SELECT COUNT(*) AS messages, COUNT(DISTINCT user_id) AS active
               FROM mg_group_message_events
               WHERE chat_id=? AND event_at>=? AND event_at<?""",
            (str(chat_id), start.isoformat(), end.isoformat()),
        ).fetchone()
    return int(row["messages"] or 0), int(row["active"] or 0)


def _hourly(chat_id, start, end):
    with connect() as db:
        rows = db.execute(
            """SELECT CAST(substr(event_at,12,2) AS INTEGER) AS hour, COUNT(*) AS n
               FROM mg_group_message_events
               WHERE chat_id=? AND event_at>=? AND event_at<?
               GROUP BY hour ORDER BY n DESC, hour ASC""",
            (str(chat_id), start.isoformat(), end.isoformat()),
        ).fetchall()
    return [(int(row["hour"]), int(row["n"])) for row in rows]


def _analytics(chat_id):
    now = datetime.now(timezone.utc)
    last_start = now - timedelta(days=7)
    previous_start = now - timedelta(days=14)
    last_messages, last_active = _period_counts(chat_id, last_start, now)
    prev_messages, prev_active = _period_counts(chat_id, previous_start, last_start)
    peak = _hourly(chat_id, last_start, now)[:5]
    with connect() as db:
        members = db.execute(
            "SELECT COUNT(*) FROM mg_group_members WHERE chat_id=?", (str(chat_id),)
        ).fetchone()[0]
        top = db.execute(
            """SELECT m.user_id,m.first_name,m.message_count,
                      COUNT(e.message_id) AS recent
               FROM mg_group_members m LEFT JOIN mg_group_message_events e
                 ON e.chat_id=m.chat_id AND e.user_id=m.user_id AND e.event_at>=?
               WHERE m.chat_id=? GROUP BY m.user_id
               ORDER BY recent DESC,m.message_count DESC LIMIT 5""",
            (last_start.isoformat(), str(chat_id)),
        ).fetchall()
    if prev_messages:
        delta = (last_messages - prev_messages) * 100.0 / prev_messages
        trend = f"{delta:+.1f}٪"
        direction = "رشد" if delta > 5 else ("کاهش" if delta < -5 else "تقریباً ثابت")
    elif last_messages:
        trend, direction = "داده مقایسه‌ای کافی نیست", "شروع ثبت"
    else:
        trend, direction = "بدون داده کافی", "نامشخص"
    lines = [
        "🧠 <b>تحلیل هوشمند فعالیت گروه</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"💬 پیام‌های ۷ روز اخیر: <b>{last_messages:,}</b>",
        f"👥 اعضای فعال ۷ روز اخیر: <b>{last_active:,}</b>",
        f"📊 پیام‌های ۷ روز قبل: <b>{prev_messages:,}</b>",
        f"📈 تغییر نسبت به هفته قبل: <b>{_esc(trend,40)}</b> — {direction}",
        f"🗂 اعضای ثبت‌شده از زمان رصد: <b>{int(members):,}</b>",
        "",
        "<b>⏰ ساعات پرترافیک (بر اساس ساعت UTC)</b>",
    ]
    lines.extend(f"• ساعت {hour:02d}:۰۰ — {count:,} پیام" for hour, count in peak)
    if not peak:
        lines.append("برای محاسبه ساعات پرترافیک هنوز داده‌ای ثبت نشده است.")
    lines.extend(["", "<b>🏆 پنج عضو فعال‌تر در هفته اخیر</b>"])
    visible = [r for r in top if int(r["recent"] or 0) > 0]
    lines.extend(
        f"• {_esc(r['first_name'] or r['user_id'],50)} — {int(r['recent']):,} پیام"
        for r in visible
    )
    if not visible:
        lines.append("هنوز فعالیت هفتگی ثبت نشده است.")
    lines.extend([
        "",
        "ℹ️ این تحلیل فقط پیام‌هایی را می‌شمارد که ربات هنگام فعال بودن دریافت و ثبت کرده است؛ ساعت‌ها UTC هستند و شاخص‌ها به‌تنهایی نشانه تخلف یا کیفیت اعضا نیستند."
    ])
    return "\n".join(lines)


def _member_analytics(chat_id, user_id):
    now = datetime.now(timezone.utc)
    with connect() as db:
        member = db.execute(
            """SELECT first_name,username,message_count,joined_at,last_seen
               FROM mg_group_members WHERE chat_id=? AND user_id=?""",
            (str(chat_id), str(user_id)),
        ).fetchone()
        counts = db.execute(
            """SELECT
               SUM(CASE WHEN event_at>=? THEN 1 ELSE 0 END) AS d7,
               SUM(CASE WHEN event_at>=? THEN 1 ELSE 0 END) AS d30,
               MAX(event_at) AS latest
               FROM mg_group_message_events WHERE chat_id=? AND user_id=?""",
            ((now-timedelta(days=7)).isoformat(),
             (now-timedelta(days=30)).isoformat(), str(chat_id), str(user_id)),
        ).fetchone()
    if not member:
        return "برای این شناسه هنوز پرونده فعالیتی در این گروه ثبت نشده است."
    d7, d30 = int(counts["d7"] or 0), int(counts["d30"] or 0)
    if d7:
        status = "فعال در ۷ روز اخیر"
    elif d30:
        status = "کم‌فعال در ۳۰ روز اخیر"
    else:
        status = "بدون پیام ثبت‌شده در ۳۰ روز اخیر"
    return (
        "👤 <b>تحلیل فعالیت عضو</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"نام: <b>{_esc(member['first_name'] or member['username'] or user_id,70)}</b>\n"
        f"شناسه: <code>{_esc(user_id,40)}</code>\n"
        f"پیام ثبت‌شده در ۷ روز: <b>{d7}</b>\n"
        f"پیام ثبت‌شده در ۳۰ روز: <b>{d30}</b>\n"
        f"مجموع پیام‌های ثبت‌شده: <b>{int(member['message_count'] or 0)}</b>\n"
        f"آخرین فعالیت ثبت‌شده: <code>{_esc(counts['latest'] or member['last_seen'] or 'نامشخص',35)}</code>\n"
        f"وضعیت فعالیت: <b>{status}</b>\n\n"
        "این گزارش جایگزین فهرست رسمی اعضای فعلی بله نیست."
    )


def _low_activity(chat_id):
    cutoff = (datetime.now(timezone.utc)-timedelta(days=14)).isoformat()
    with connect() as db:
        rows = db.execute(
            """SELECT user_id,first_name,last_seen,message_count
               FROM mg_group_members WHERE chat_id=? AND last_seen<?
               ORDER BY last_seen ASC LIMIT 15""",
            (str(chat_id), cutoff),
        ).fetchall()
    if not rows:
        return "🟢 عضوی با آخرین فعالیت ثبت‌شده بیش از ۱۴ روز قبل پیدا نشد."
    lines = ["📉 <b>اعضای کم‌فعال بر اساس داده ربات</b>",
             "این فهرست فقط اعضای ثبت‌شده در پایگاه داده است و خروج آن‌ها از گروه را ثابت نمی‌کند."]
    lines.extend(
        f"• {_esc(r['first_name'] or r['user_id'],50)} | "
        f"آخرین مشاهده: {_esc(str(r['last_seen'])[:10],15)} | "
        f"{int(r['message_count'] or 0)} پیام کل"
        for r in rows
    )
    return "\n".join(lines)


def handle_message(bot, message):
    text = _norm(message.get("text") or "")
    if not text:
        return False
    chat = message.get("chat") or {}
    if chat.get("type") not in _GROUPS:
        return False
    chat_id = chat.get("id")
    if chat_id is None:
        return False
    sender = message.get("from") or message.get("from_user") or {}
    _ensure()

    if text in {"تحلیل هوشمند گروه", "گزارش هوشمند گروه"}:
        if not _is_admin(bot, chat, sender):
            _send(bot, chat_id, "⛔ این گزارش فقط برای مدیران تأییدشده گروه است.")
        else:
            _send(bot, chat_id, _analytics(chat_id))
        return True

    if text == "ساعات طلایی گروه":
        if not _is_admin(bot, chat, sender):
            _send(bot, chat_id, "⛔ فقط مدیران گروه به این گزارش دسترسی دارند.")
            return True
        now = datetime.now(timezone.utc)
        rows = _hourly(chat_id, now-timedelta(days=30), now)
        body = ["⏰ <b>ساعات پرترافیک ۳۰ روز اخیر (UTC)</b>"]
        body.extend(f"• {hour:02d}:۰۰ — {count:,} پیام" for hour, count in rows[:10])
        _send(bot, chat_id, "\n".join(body) if rows else "هنوز داده کافی ثبت نشده است.")
        return True

    if text == "تحلیل عضو" or text.startswith("تحلیل عضو "):
        if not _is_admin(bot, chat, sender):
            _send(bot, chat_id, "⛔ فقط مدیران گروه به تحلیل اعضا دسترسی دارند.")
            return True
        user_id = text[len("تحلیل عضو"):].strip()
        if not user_id:
            reply = message.get("reply_to_message") or {}
            member = reply.get("from") or reply.get("from_user") or {}
            user_id = str(member.get("id") or "")
        if not user_id:
            _send(bot, chat_id, "روی پیام عضو ریپلای کن یا بنویس: تحلیل عضو شناسه")
        else:
            _send(bot, chat_id, _member_analytics(chat_id, user_id))
        return True

    if text == "اعضای کم‌فعال":
        if not _is_admin(bot, chat, sender):
            _send(bot, chat_id, "⛔ فقط مدیران گروه به این فهرست دسترسی دارند.")
        else:
            _send(bot, chat_id, _low_activity(chat_id))
        return True

    if text.startswith("یادداشت مدیریتی "):
        if not _is_admin(bot, chat, sender):
            _send(bot, chat_id, "⛔ فقط مدیران گروه می‌توانند یادداشت ثبت کنند.")
            return True
        note = text[len("یادداشت مدیریتی "):].strip()
        if not 4 <= len(note) <= 500:
            _send(bot, chat_id, "متن یادداشت باید بین ۴ تا ۵۰۰ نویسه باشد.")
            return True
        with connect() as db:
            cur = db.execute(
                "INSERT INTO mgp_admin_notes(chat_id,actor_id,note,created_at) VALUES(?,?,?,?)",
                (str(chat_id), str(sender.get("id")), note,
                 datetime.now(timezone.utc).isoformat()),
            )
        _send(bot, chat_id, f"📝 یادداشت مدیریتی #{cur.lastrowid} ثبت شد.")
        return True

    if text == "یادداشت‌های مدیریتی":
        if not _is_admin(bot, chat, sender):
            _send(bot, chat_id, "⛔ فقط مدیران گروه می‌توانند یادداشت‌ها را ببینند.")
            return True
        with connect() as db:
            rows = db.execute(
                "SELECT id,actor_id,note,created_at FROM mgp_admin_notes WHERE chat_id=? ORDER BY id DESC LIMIT 15",
                (str(chat_id),),
            ).fetchall()
        lines = ["📝 <b>یادداشت‌های مدیریتی گروه</b>"]
        lines.extend(
            f"#{r['id']} | مدیر <code>{_esc(r['actor_id'],30)}</code> | "
            f"{_esc(r['created_at'][:16],25)}\n{_esc(r['note'],500)}"
            for r in rows
        )
        _send(bot, chat_id, "\n\n".join(lines) if rows else "یادداشتی ثبت نشده است.")
        return True

    if text == "راهنمای تحلیل":
        _send(bot, chat_id,
              "🧠 <b>راهنمای تحلیل پیشرفته</b>\n"
              "• تحلیل هوشمند گروه — مقایسه هفته جاری و قبلی، اعضای فعال و ساعات پرترافیک\n"
              "• ساعات طلایی گروه — توزیع پیام‌ها در ۳۰ روز اخیر\n"
              "• تحلیل عضو شناسه — آمار فعالیت یک عضو (یا ریپلای روی پیام او)\n"
              "• اعضای کم‌فعال — اعضای ثبت‌شده با بیش از ۱۴ روز بدون پیام ثبت‌شده\n"
              "• یادداشت مدیریتی متن — ثبت یادداشت داخلی مدیران\n"
              "• یادداشت‌های مدیریتی — مشاهده ۱۵ یادداشت اخیر")
        return True
    return False
