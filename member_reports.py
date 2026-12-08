"""Privacy-conscious, persistent member-to-admin message reporting for groups."""
import html
import re
from datetime import datetime, timedelta, timezone

from database import connect
from moderation_service import is_group_admin

def _ensure_table():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mg_member_reports(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL,
            reporter_id TEXT NOT NULL,
            reporter_name TEXT NOT NULL DEFAULT '',
            target_user_id TEXT NOT NULL,
            target_name TEXT NOT NULL DEFAULT '',
            target_message_id TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL,
            closed_by TEXT NOT NULL DEFAULT '',
            closed_at TEXT NOT NULL DEFAULT ''
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_mg_member_reports_open ON mg_member_reports(chat_id,status,id)")

def _send(bot, chat_id, text):
    return bot.send_message(chat_id, text, parse_mode="HTML")

def handle_member_report_message(bot, message):
    chat = message.get("chat") or {}
    if chat.get("type") not in ("group", "supergroup"):
        return False
    text = str(message.get("text") or "").strip()
    if not text:
        return False
    reporter = message.get("from") or message.get("from_user") or {}
    reporter_id = reporter.get("id")
    chat_id = chat.get("id")
    if reporter_id is None or chat_id is None:
        return False

    if text in ("گزارش‌های باز", "گزارش های باز", "صف گزارش‌ها", "صف گزارش ها"):
        if is_group_admin(bot, chat_id, reporter_id) is not True:
            _send(bot, chat_id, "⛔ مشاهده صف گزارش‌ها فقط برای مدیران تأییدشده همین گروه مجاز است.")
            return True
        _ensure_table()
        with connect() as db:
            rows = db.execute(
                "SELECT id,reporter_name,target_name,target_message_id,reason,created_at FROM mg_member_reports WHERE chat_id=? AND status='open' ORDER BY id DESC LIMIT 10",
                (str(chat_id),),
            ).fetchall()
            count = db.execute(
                "SELECT COUNT(*) AS n FROM mg_member_reports WHERE chat_id=? AND status='open'",
                (str(chat_id),),
            ).fetchone()["n"]
        if not rows:
            _send(bot, chat_id, "『 <b>MASIH GUARD</b> 』\\n📋 هیچ گزارش بازی در صف نیست.")
            return True
        lines = []
        for row in rows:
            reason = html.escape(row["reason"] or "بدون توضیح")
            lines.append(f"#{row['id']} | {html.escape(row['target_name'] or 'عضو')} | پیام {html.escape(row['target_message_id'])}\\nگزارش‌دهنده: {html.escape(row['reporter_name'] or 'عضو')} | دلیل: {reason}")
        _send(bot, chat_id, "『 <b>MASIH GUARD</b> 』\\n📋 <b>صف گزارش‌های باز</b>\\n"
              + "\\n━━━━━━━━━━━━━━━━━━\\n".join(lines)
              + f"\\n\\nمجموع گزارش‌های باز: <b>{count}</b>\\nبستن: <code>بستن گزارش ۱۲</code>")
        return True

    close = re.fullmatch(r"بستن گزارش\\s+(\\d+)", text)
    if close:
        if is_group_admin(bot, chat_id, reporter_id) is not True:
            _send(bot, chat_id, "⛔ بستن گزارش فقط برای مدیران تأییدشده همین گروه مجاز است.")
            return True
        _ensure_table()
        with connect() as db:
            cur = db.execute(
                "UPDATE mg_member_reports SET status='closed',closed_by=?,closed_at=? WHERE id=? AND chat_id=? AND status='open'",
                (str(reporter_id), datetime.now(timezone.utc).isoformat(), int(close.group(1)), str(chat_id)),
            )
        if cur.rowcount:
            _send(bot, chat_id, f"✅ گزارش <b>#{close.group(1)}</b> بسته شد.")
        else:
            _send(bot, chat_id, "ℹ️ گزارش باز با این شماره در همین گروه پیدا نشد.")
        return True

    if text != "گزارش" and not text.startswith("گزارش "):
        return False
    reply = message.get("reply_to_message") or message.get("reply_to") or {}
    target = reply.get("from") or reply.get("from_user") or reply.get("sender") or {}
    target_id = target.get("id")
    target_message_id = reply.get("message_id") or reply.get("id")
    if target_id is None or target_message_id is None:
        _send(bot, chat_id, "برای گزارش، به پیام موردنظر ریپلای کنید و بنویسید <code>گزارش</code>.")
        return True
    if str(target_id) == str(reporter_id):
        _send(bot, chat_id, "⚠️ نمی‌توانید پیام خودتان را گزارش کنید.")
        return True
    reason = text[5:].strip()[:200] if text.startswith("گزارش ") else ""
    _ensure_table()
    now = datetime.now(timezone.utc)
    with connect() as db:
        duplicate = db.execute(
            "SELECT id FROM mg_member_reports WHERE chat_id=? AND reporter_id=? AND target_message_id=? AND status='open'",
            (str(chat_id), str(reporter_id), str(target_message_id)),
        ).fetchone()
        if duplicate:
            report_id = int(duplicate["id"])
            _send(bot, chat_id, f"ℹ️ این پیام را قبلاً گزارش کرده‌اید. شماره پیگیری: <b>#{report_id}</b>.")
            return True
        recent = db.execute(
            "SELECT COUNT(*) AS n FROM mg_member_reports WHERE chat_id=? AND reporter_id=? AND created_at>=?",
            (str(chat_id), str(reporter_id), (now - timedelta(hours=1)).isoformat()),
        ).fetchone()["n"]
        if int(recent) >= 5:
            _send(bot, chat_id, "⏳ سقف ثبت گزارش شما در یک ساعت اخیر تکمیل شده است.")
            return True
        cur = db.execute(
            """INSERT INTO mg_member_reports(chat_id,reporter_id,reporter_name,target_user_id,target_name,target_message_id,reason,status,created_at)
               VALUES(?,?,?,?,?,?,?,'open',?)""",
            (str(chat_id), str(reporter_id), str(reporter.get("first_name") or reporter.get("username") or "")[:80],
             str(target_id), str(target.get("first_name") or target.get("username") or "")[:80],
             str(target_message_id), reason, now.isoformat()),
        )
        report_id = int(cur.lastrowid)
    _send(bot, chat_id, f"『 <b>MASIH GUARD</b> 』\\n✅ گزارش شما با شماره <b>#{report_id}</b> برای بررسی مدیران ثبت شد. متن پیام گزارش‌شده در پایگاه داده ذخیره نمی‌شود.")
    return True
