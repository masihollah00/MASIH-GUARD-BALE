"""Group-scoped activity badges and non-cash recognition rewards."""
import html
import json
import logging
from database import connect
from moderation_service import is_group_admin

log = logging.getLogger("masih-guard-member-rewards")
GROUP_TYPES = {"group", "supergroup"}
BADGES = (
    (1, "تازه‌وارد فعال", "🌱", "رسیدن به لول ۱"),
    (5, "عضو پرتلاش", "🔥", "رسیدن به لول ۵"),
    (10, "ستاره گروه", "⭐", "رسیدن به لول ۱۰"),
    (25, "قهرمان گروه", "🏆", "رسیدن به لول ۲۵"),
    (50, "اسطوره گروه", "👑", "رسیدن به لول ۵۰"),
)
TITLES = {
    "فعال": 1,
    "ستاره": 3,
    "نگهبان": 5,
    "اسطوره": 10,
}


def _ensure():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mg_member_rewards(
            chat_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            spent_points INTEGER NOT NULL DEFAULT 0,
            bonus_points INTEGER NOT NULL DEFAULT 0,
            equipped_title TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_id,user_id)
        )""")
        columns = {row[1] for row in db.execute("PRAGMA table_info(mg_member_rewards)").fetchall()}
        if "bonus_points" not in columns:
            db.execute("ALTER TABLE mg_member_rewards ADD COLUMN bonus_points INTEGER NOT NULL DEFAULT 0")
        db.execute("""CREATE TABLE IF NOT EXISTS mg_member_reward_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            actor_id TEXT NOT NULL DEFAULT '',
            event_type TEXT NOT NULL,
            amount INTEGER NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_mg_reward_events_member ON mg_member_reward_events(chat_id,user_id,id)")


def _member(chat_id, user_id):
    _ensure()
    with connect() as db:
        row = db.execute(
            "SELECT message_count,first_name,username FROM mg_group_members WHERE chat_id=? AND user_id=?",
            (str(chat_id), str(user_id)),
        ).fetchone()
        reward = db.execute(
            "SELECT spent_points,bonus_points,equipped_title FROM mg_member_rewards WHERE chat_id=? AND user_id=?",
            (str(chat_id), str(user_id)),
        ).fetchone()
    count = int(row["message_count"] or 0) if row else 0
    level = count // 30
    spent = int(reward["spent_points"] or 0) if reward else 0
    bonus = int(reward["bonus_points"] or 0) if reward else 0
    return {
        "count": count, "level": level, "earned": level,
        "spent": spent, "bonus": bonus, "points": max(0, level+bonus-spent),
        "title": str(reward["equipped_title"] or "") if reward else "",
        "name": str(row["first_name"] or row["username"] or "عضو") if row else "عضو",
    }


def _badges(level):
    return [item for item in BADGES if level >= item[0]]


def _profile(chat_id, user_id):
    info = _member(chat_id, user_id)
    badges = _badges(info["level"])
    next_badge = next((b for b in BADGES if info["level"] < b[0]), None)
    lines = [
        "🏅 <b>باشگاه افتخارات گروه</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"👤 عضو: <b>{html.escape(info['name'])}</b>",
        f"⭐ لِول: <b>{info['level']}</b>",
        f"🎖️ نشان‌یار قابل‌استفاده: <b>{info['points']}</b>",
        f"🏷️ عنوان انتخابی: <b>{html.escape(info['title'] or 'بدون عنوان')}</b>",
        "",
        "<b>نشان‌های کسب‌شده</b>",
    ]
    lines.extend([f"{b[2]} {b[1]} — {b[3]}" for b in badges] or ["هنوز نشانی کسب نشده است؛ فعالیت را ادامه بده."])
    if next_badge:
        lines.extend(["", f"🎯 نشان بعدی: {next_badge[2]} {next_badge[1]} در لِول {next_badge[0]}"])
    lines.extend(["", "هر ۳۰ پیام معتبر یک لِول و یک نشان‌یار ایجاد می‌کند. نشان‌یارها پول واقعی یا الماس نیستند و فقط در همین گروه کاربرد دارند."])
    return "\n".join(lines)


def _store():
    lines = ["🛍️ <b>فروشگاه افتخارات گروه</b>", "━━━━━━━━━━━━━━━━━━",
             "با نشان‌یارهای فعالیت می‌توانی عنوان نمایشی گروهی بخری:"]
    lines.extend([f"• <b>{name}</b> — {cost} نشان‌یار | «خرید عنوان {name}»" for name, cost in TITLES.items()])
    lines.append("\nنشان‌یار فقط از لِول فعالیت به دست می‌آید؛ خرید و فروش پولی ندارد.")
    return "\n".join(lines)


def _history(chat_id, user_id, limit=10):
    _ensure()
    info = _member(chat_id, user_id)
    with connect() as db:
        rows = db.execute(
            """SELECT event_type,amount,details,actor_id,created_at
               FROM mg_member_reward_events
               WHERE chat_id=? AND user_id=?
               ORDER BY id DESC LIMIT ?""",
            (str(chat_id), str(user_id), max(1, min(20, int(limit)))),
        ).fetchall()
    lines = [
        "🧾 <b>تاریخچه نشان‌یار شما</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"🎖️ موجودی فعلی: <b>{info['points']}</b>",
    ]
    if not rows:
        lines.extend(["", "هنوز تراکنشی برای این عضو ثبت نشده است."])
    else:
        lines.extend(["", "<b>آخرین تراکنش‌ها</b>"])
        for row in rows:
            amount = int(row["amount"] or 0)
            sign = "+" if amount > 0 else ""
            if row["event_type"] == "title_purchase":
                description = f"خرید عنوان «{row['details']}»"
            elif row["event_type"] == "admin_gift":
                description = "هدیه نشان‌یار از مدیر"
            else:
                description = "تغییر موجودی"
            date = str(row["created_at"] or "")[:16]
            lines.append(
                f"• {html.escape(description)}: <b>{sign}{amount}</b>"
                + (f" <text>{html.escape(date)}</text>" if date else "")
            )
    lines.extend(["", "امتیازها مجازی‌اند و فقط در همین گروه اعتبار دارند."])
    return "\\n".join(lines)


def handle_member_rewards_message(bot, message):
    chat = message.get("chat") or {}
    actor = message.get("from") or message.get("from_user") or {}
    chat_id, user_id = chat.get("id"), actor.get("id")
    text = str(message.get("text") or "").strip()
    if chat.get("type") not in GROUP_TYPES or chat_id is None or user_id is None:
        return False
    normalized = text.replace("ي", "ی").replace("ك", "ک").strip()
    if normalized in {"نشان‌های من", "نشان های من", "افتخارات من", "امتیاز فعالیت", "نشان‌یار من"}:
        bot.send_message(chat_id, _profile(chat_id, user_id), parse_mode="HTML")
        return True
    if normalized in {"تاریخچه نشان‌یار من", "تاریخچه نشان یار من", "سوابق نشان‌یار من", "سوابق نشان یار من"}:
        bot.send_message(chat_id, _history(chat_id, user_id), parse_mode="HTML")
        return True
    if normalized in {"فروشگاه افتخارات", "فروشگاه نشان‌ها", "فروشگاه نشان ها"}:
        bot.send_message(chat_id, _store(), parse_mode="HTML")
        return True
    if normalized.startswith("خرید عنوان "):
        title = normalized[len("خرید عنوان "):].strip()
        cost = TITLES.get(title)
        if cost is None:
            bot.send_message(chat_id, "عنوان انتخاب‌شده در فروشگاه ثبت نشده است. برای مشاهده عنوان‌های قابل دریافت، بخش «فروشگاه افتخارات» را باز کنید.")
            return True
        _ensure()
        # Serialize balance check + purchase so concurrent commands cannot overspend.
        result = "purchased"
        available = 0
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            member_row = db.execute(
                "SELECT message_count FROM mg_group_members WHERE chat_id=? AND user_id=?",
                (str(chat_id), str(user_id)),
            ).fetchone()
            reward_row = db.execute(
                "SELECT spent_points,bonus_points,equipped_title FROM mg_member_rewards WHERE chat_id=? AND user_id=?",
                (str(chat_id), str(user_id)),
            ).fetchone()
            current_title = str(reward_row["equipped_title"] or "") if reward_row else ""
            earned = (int(member_row["message_count"] or 0) // 30) if member_row else 0
            spent = int(reward_row["spent_points"] or 0) if reward_row else 0
            bonus = int(reward_row["bonus_points"] or 0) if reward_row else 0
            available = max(0, earned + bonus - spent)
            if current_title == title:
                result = "already_equipped"
            elif available < cost:
                result = "insufficient"
            else:
                db.execute(
                    """INSERT INTO mg_member_rewards(chat_id,user_id,spent_points,equipped_title)
                       VALUES(?,?,?,?) ON CONFLICT(chat_id,user_id) DO UPDATE SET
                       spent_points=mg_member_rewards.spent_points+excluded.spent_points,
                       equipped_title=excluded.equipped_title,updated_at=CURRENT_TIMESTAMP""",
                    (str(chat_id), str(user_id), cost, title),
                )
                db.execute(
                    """INSERT INTO mg_member_reward_events
                       (chat_id,user_id,actor_id,event_type,amount,details)
                       VALUES(?,?,?,?,?,?)""",
                    (str(chat_id), str(user_id), str(user_id), "title_purchase", -cost, title),
                )
        # Never hold a SQLite write lock while making a network request.
        if result == "already_equipped":
            bot.send_message(chat_id, f"🏷️ عنوان «{html.escape(title)}» از قبل روی پروفایل شما فعال است؛ امتیازی کم نشد و هیچ هزینه‌ای از موجودی کسر نشد.", parse_mode="HTML")
        elif result == "insufficient":
            bot.send_message(chat_id, f"امتیاز نشان‌یار کافی نیست. برای دریافت این عنوان به {cost} نشان‌یار نیاز دارید؛ موجودی فعلی شما {available} است.")
        else:
            bot.send_message(chat_id, f"🎉 عنوان «{html.escape(title)}» با موفقیت به پروفایل فعالیت شما افزوده شد.", parse_mode="HTML")
        return True
    if normalized.startswith("اهدای نشان‌یار ") or normalized.startswith("اهدای نشان یار "):
        if is_group_admin(bot, chat_id, user_id) is not True:
            bot.send_message(chat_id, "⛔ اهدای نشان‌یار فقط در اختیار مالک یا مدیر تأییدشده همین گروه است.")
            return True
        reply = message.get("reply_to_message") or message.get("reply_to") or {}
        target = reply.get("from") or reply.get("from_user") or {}
        parts = normalized.split()
        try:
            amount = int(parts[-1].translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")))
        except (ValueError, IndexError):
            amount = 0
        if not target.get("id") or target.get("is_bot") or amount < 1 or amount > 100:
            bot.send_message(chat_id, "برای اهدای نشان‌یار، به پیام عضو موردنظر پاسخ دهید و فرمانی مانند «اهدای نشان‌یار ۳» ارسال کنید. مقدار مجاز: ۱ تا ۱۰۰.")
            return True
        _ensure()
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO mg_member_rewards(chat_id,user_id,bonus_points,equipped_title)
                   VALUES(?,?,?, '') ON CONFLICT(chat_id,user_id) DO UPDATE SET
                   bonus_points=mg_member_rewards.bonus_points+excluded.bonus_points,updated_at=CURRENT_TIMESTAMP""",
                (str(chat_id), str(target["id"]), amount),
            )
            db.execute(
                """INSERT INTO mg_member_reward_events
                   (chat_id,user_id,actor_id,event_type,amount,details)
                   VALUES(?,?,?,?,?,?)""",
                (str(chat_id), str(target["id"]), str(user_id), "admin_gift", amount, ""),
            )
        bot.send_message(chat_id, f"🎁 تعداد {amount} نشان‌یار با موفقیت به عضو موردنظر اهدا شد.")
        return True
    return False
