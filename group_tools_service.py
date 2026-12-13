"""Group welcome/leave, pin, stats and permission-checked tag panel."""
import html
import logging
import time
from datetime import datetime, timezone, timedelta
from database import connect, get_group_settings, set_group_settings
from config import TIMEZONE
from moderation_service import is_group_admin
from advanced_group_features import record_message_event, alias_list_text, group_vip_active, send_daily_group_report, send_group_stats_report, _report_metrics, _top_chatters

GROUP_TYPES = ("group", "supergroup")
log = logging.getLogger("masih-guard-group-tools")


def _ensure():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mg_group_members(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL, first_name TEXT NOT NULL DEFAULT '',
            username TEXT NOT NULL DEFAULT '', joined_at TEXT, last_seen TEXT NOT NULL,
            message_count INTEGER NOT NULL DEFAULT 0, last_xp_at TEXT, PRIMARY KEY(chat_id,user_id))""")
        columns = {row[1] for row in db.execute("PRAGMA table_info(mg_group_members)").fetchall()}
        if "last_xp_at" not in columns:
            db.execute("ALTER TABLE mg_group_members ADD COLUMN last_xp_at TEXT")
        db.execute("""CREATE TABLE IF NOT EXISTS mg_daily_mission_activity(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL, activity_date TEXT NOT NULL,
            message_count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(chat_id,user_id,activity_date))""")
        db.execute("""CREATE TABLE IF NOT EXISTS mg_daily_mission_rewards(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL, activity_date TEXT NOT NULL,
            mission_key TEXT NOT NULL, reward_points INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY(chat_id,user_id,activity_date,mission_key))""")
        db.execute("""CREATE TABLE IF NOT EXISTS mg_mission_point_spends(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL, user_id TEXT NOT NULL,
            points INTEGER NOT NULL, purpose TEXT NOT NULL, created_at TEXT NOT NULL)""")


def _welcome_html(chat, member, settings, message):
    first = str(member.get("first_name") or "").strip()
    last = str(member.get("last_name") or "").strip()
    display = " ".join(part for part in (first, last) if part) or "دوست جدید"
    member_id = member.get("id")
    safe_name = html.escape(display)
    mention = f'<a href="tg://user?id={html.escape(str(member_id), quote=True)}">{safe_name}</a>' if member_id is not None else f"<b>{safe_name}</b>"
    title = html.escape(str(chat.get("title") or "گروه"))
    try:
        local_time = datetime.fromtimestamp(float(message.get("date")), timezone.utc).astimezone(TIMEZONE)
    except (TypeError, ValueError, OverflowError, OSError):
        local_time = datetime.now(TIMEZONE)
    weekday_names = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")
    week_number = local_time.isocalendar().week
    username = str(member.get("username") or "").strip()
    username_html = "@" + html.escape(username) if username else "ندارد"
    replacements = {
        "__MG_NAME__": mention, "__MG_GROUP__": title,
        "__MG_TIME__": html.escape(local_time.strftime("%H:%M:%S")),
        "__MG_DATE__": html.escape(local_time.strftime("%Y/%m/%d")),
        "__MG_WEEKDAY__": html.escape(weekday_names[local_time.weekday()]),
        "__MG_WEEK__": str(week_number),
        "__MG_USERNAME__": username_html,
        "__MG_ID__": html.escape(str(member_id or "نامشخص")),
        "__MG_GROUP_ID__": html.escape(str(chat.get("id") or "نامشخص")),
    }
    template = str(settings.get("welcome_text") or
        "👋 سلام {name}! به جمع اعضای گروه {group} خوش آمدی.\n"
        "📅 {weekday} | هفته {week} | {date}\n"
        "⏰ ساعت ورود: {time}\n🆔 شناسه: {id}\n🌟 حضورت باعث خوشحالی ماست.")
    for key, token in (("name", "__MG_NAME__"), ("group", "__MG_GROUP__"),
                       ("time", "__MG_TIME__"), ("date", "__MG_DATE__"),
                       ("weekday", "__MG_WEEKDAY__"), ("week", "__MG_WEEK__"),
                       ("username", "__MG_USERNAME__"), ("id", "__MG_ID__"),
                       ("group_id", "__MG_GROUP_ID__")):
        template = template.replace("{" + key + "}", token)
    rendered = html.escape(template)
    for token, value in replacements.items():
        rendered = rendered.replace(token, value)
    if settings.get("mgx_onboarding_enabled", True):
        rendered += html.escape("\n\n📌 راهنمای شروع: قوانین گروه را بخوان، از فرمان «راهنما» استفاده کن و برای پشتیبانی خصوصی فرمان «تیکت موضوع» را بفرست.")
    brand = str(settings.get("mgx_brand_name") or "").strip()
    if brand:
        rendered += "\n\n🏷 " + html.escape(brand[:70])
    return rendered


def _goodbye_html(chat, member, settings, message):
    first = str(member.get("first_name") or "").strip()
    last = str(member.get("last_name") or "").strip()
    display = " ".join(part for part in (first, last) if part) or "یکی از اعضا"
    member_id = member.get("id")
    safe_name = html.escape(display)
    mention = f'<a href="tg://user?id={html.escape(str(member_id), quote=True)}">{safe_name}</a>' if member_id is not None else f"<b>{safe_name}</b>"
    title = html.escape(str(chat.get("title") or "گروه"))
    try:
        local_time = datetime.fromtimestamp(float(message.get("date")), timezone.utc).astimezone(TIMEZONE)
    except (TypeError, ValueError, OverflowError, OSError):
        local_time = datetime.now(TIMEZONE)
    weekday_names = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")
    values = {
        "__MG_NAME__": mention, "__MG_GROUP__": title,
        "__MG_TIME__": html.escape(local_time.strftime("%H:%M:%S")),
        "__MG_DATE__": html.escape(local_time.strftime("%Y/%m/%d")),
        "__MG_WEEKDAY__": html.escape(weekday_names[local_time.weekday()]),
        "__MG_WEEK__": str(local_time.isocalendar().week),
        "__MG_ID__": html.escape(str(member_id or "نامشخص")),
    }
    template = str(settings.get("goodbye_text") or
        "🚪 {name} گروه {group} را ترک کرد.\n📅 {weekday}، {date} | ⏰ {time}")
    for key, token in (("name","__MG_NAME__"),("group","__MG_GROUP__"),
                       ("time","__MG_TIME__"),("date","__MG_DATE__"),
                       ("weekday","__MG_WEEKDAY__"),("week","__MG_WEEK__"),("id","__MG_ID__")):
        template = template.replace("{"+key+"}",token)
    rendered = html.escape(template)
    for token,value in values.items(): rendered=rendered.replace(token,value)
    return rendered


def record_group_activity(bot, message):
    chat = message.get("chat") or {}
    if chat.get("type") not in GROUP_TYPES:
        return
    chat_id = chat.get("id")
    _ensure()
    event_recorded = record_message_event(message)
    now = datetime.now(timezone.utc).isoformat()
    sender = message.get("from") or message.get("from_user") or {}
    # Count each unique, human-authored message once. The event table deduplicates
    # repeated update delivery; moderation runs before this function in main.py.
    level_up = None
    if event_recorded and sender.get("id") is not None and not sender.get("is_bot"):
        with connect() as db:
            row = db.execute("""INSERT INTO mg_group_members
                (chat_id,user_id,first_name,username,last_seen,message_count,last_xp_at)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(chat_id,user_id) DO UPDATE SET
                first_name=excluded.first_name,username=excluded.username,
                last_seen=excluded.last_seen,
                message_count=mg_group_members.message_count+1,
                last_xp_at=excluded.last_xp_at
                RETURNING message_count""",
                (str(chat_id),str(sender["id"]),str(sender.get("first_name") or "عضو"),
                 str(sender.get("username") or ""),now,1,now)).fetchone()
            count = int(row["message_count"] if hasattr(row, "keys") else row[0])
            if count > 0 and count % 30 == 0:
                level_up = count // 30
        daily_count, mission_rewards = _record_daily_missions(chat_id, sender["id"])
    else:
        mission_rewards = []
    if mission_rewards:
        reward_lines = [f"🏅 {html.escape(title)}: <b>+{points}</b> امتیاز" for title, points in mission_rewards]
        try:
            bot.send_message(
                chat_id,
                "🎯 <b>ماموریت روزانه تکمیل شد!</b>\n" + "\n".join(reward_lines) +
                "\nامتیازها مجازی‌اند و ارزش مالی ندارند.",
                parse_mode="HTML",
            )
        except Exception:
            log.exception("Could not send daily mission reward notice in chat %s", chat_id)
    if level_up is not None:
        display = " ".join(
            part for part in (
                str(sender.get("first_name") or "").strip(),
                str(sender.get("last_name") or "").strip(),
            ) if part
        ) or "عضو"
        mention = (
            f'<a href="tg://user?id={html.escape(str(sender["id"]), quote=True)}">'
            f'{html.escape(display[:70])}</a>'
        )
        try:
            bot.send_message(
                chat_id,
                "🏆 <b>ارتقای سطح فعالیت</b>\n"
                f"آفرین {mention}! به سطح <b>{level_up}</b> رسیدی.\n"
                "با هر ۳۰ پیام یکتای ثبت‌شده، یک سطح بالاتر می‌روی.",
                parse_mode="HTML",
            )
        except Exception:
            log.exception("Could not send level-up notice in chat %s", chat_id)
    settings = get_group_settings(chat_id)
    for member in message.get("new_chat_members") or []:
        if member.get("is_bot"):
            continue
        with connect() as db:
            db.execute("""INSERT INTO mg_group_members
                (chat_id,user_id,first_name,username,joined_at,last_seen,message_count)
                VALUES(?,?,?,?,?,?,0) ON CONFLICT(chat_id,user_id) DO UPDATE SET
                joined_at=COALESCE(mg_group_members.joined_at,excluded.joined_at),
                first_name=excluded.first_name,username=excluded.username""",
                (str(chat_id),str(member.get("id")),str(member.get("first_name") or "عضو"),
                 str(member.get("username") or ""),now,now))
        if settings.get("welcome_enabled", True):
            try:
                bot.send_message(chat_id, _welcome_html(chat, member, settings, message), parse_mode="HTML")
            except Exception:
                log.exception("Could not send welcome message for new member in chat %s", chat_id)
    left=message.get("left_chat_member") or message.get("left_member")
    if left and not left.get("is_bot") and settings.get("goodbye_enabled", True):
        try:
            bot.send_message(chat_id, _goodbye_html(chat, left, settings, message), parse_mode="HTML")
        except Exception:
            log.exception("Could not send leave message for member in chat %s", chat_id)


DAILY_MISSIONS = (
    ("hundred", 100, 100, "شروع قدرتمند"),
    ("onefifty", 150, 150, "عضو پرتلاش"),
    ("twohundred", 200, 200, "ستاره گفتگو"),
    ("twofifty", 250, 250, "قهرمان گروه"),
    ("threehundred", 300, 300, "گفتگوگر حرفه‌ای"),
    ("fourhundred", 400, 400, "ستاره درخشان"),
    ("fivehundred", 500, 500, "اسطوره گفتگو"),
    ("sixfifty", 650, 650, "فرمانروای فعالیت"),
    ("eighthundred", 800, 800, "افسانه گروه"),
    ("onethousand", 1000, 1000, "قهرمان هزارپیام"),
)


def _daily_mission_text(chat_id, user_id):
    _ensure()
    today = datetime.now(TIMEZONE).date().isoformat()
    with connect() as db:
        row = db.execute(
            "SELECT message_count FROM mg_daily_mission_activity "
            "WHERE chat_id=? AND user_id=? AND activity_date=?",
            (str(chat_id), str(user_id), today),
        ).fetchone()
        total = int(row["message_count"] or 0) if row else 0
        rewards = db.execute(
            "SELECT COALESCE(SUM(reward_points),0) AS points FROM mg_daily_mission_rewards "
            "WHERE chat_id=? AND user_id=?",
            (str(chat_id), str(user_id)),
        ).fetchone()
        spent = db.execute(
            "SELECT COALESCE(SUM(points),0) AS points FROM mg_mission_point_spends "
            "WHERE chat_id=? AND user_id=?",
            (str(chat_id), str(user_id)),
        ).fetchone()
        earned_today = db.execute(
            "SELECT COALESCE(SUM(reward_points),0) AS points FROM mg_daily_mission_rewards "
            "WHERE chat_id=? AND user_id=? AND activity_date=?",
            (str(chat_id), str(user_id), today),
        ).fetchone()
        completed = {
            str(item["mission_key"]) for item in db.execute(
                "SELECT mission_key FROM mg_daily_mission_rewards "
                "WHERE chat_id=? AND user_id=? AND activity_date=?",
                (str(chat_id), str(user_id), today),
            ).fetchall()
        }
    lines = [
        "🎯 <b>ماموریت‌های روزانه مسیح گارد</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"💬 پیام معتبر امروز: <b>{total}</b>",
    ]
    for key, target, points, title in DAILY_MISSIONS:
        done = key in completed
        progress = min(total, target)
        status = "✅ تکمیل شد" if done else f"⏳ {progress}/{target}"
        lines.append(f"{'🏅' if done else '🔹'} {title}: {status} | پاداش: <b>{points}</b> امتیاز")
    lines.extend([
        "",
        f"✨ امتیاز مأموریت‌های امروز: <b>{int(earned_today['points'] or 0)}</b>",
        f"🏆 مجموع امتیاز کسب‌شده: <b>{int(rewards['points'] or 0)}</b>",
        f"💳 امتیاز خرج‌شده: <b>{int(spent['points'] or 0)}</b>",
        f"🪙 امتیاز قابل‌استفاده: <b>{max(0, int(rewards['points'] or 0) - int(spent['points'] or 0))}</b>",
        "🎁 هر ۱۰۰۰ امتیاز قابل‌استفاده = ۳۰ روز اشتراک رایگان همین گروه.",
        "امتیازها مجازی‌اند و ارزش مالی یا امکان برداشت ندارند.",
    ])
    return "\n".join(lines)



def _mission_leaderboard(chat_id):
    """Show earned, spent and available mission points for registered members."""
    _ensure()
    with connect() as db:
        rows = db.execute(
            """SELECT m.user_id,m.first_name,m.username,
                      COALESCE(SUM(r.reward_points),0) AS earned,
                      COALESCE((SELECT SUM(x.points) FROM mg_mission_point_spends x
                                WHERE x.chat_id=m.chat_id AND x.user_id=m.user_id),0) AS spent
               FROM mg_group_members m
               LEFT JOIN mg_daily_mission_rewards r
                 ON r.chat_id=m.chat_id AND r.user_id=m.user_id
               WHERE m.chat_id=?
               GROUP BY m.chat_id,m.user_id,m.first_name,m.username
               HAVING COALESCE(SUM(r.reward_points),0)>0
               ORDER BY (COALESCE(SUM(r.reward_points),0)-
                         COALESCE((SELECT SUM(x.points) FROM mg_mission_point_spends x
                                   WHERE x.chat_id=m.chat_id AND x.user_id=m.user_id),0)) DESC,
                        earned DESC,m.user_id ASC LIMIT 10""",
            (str(chat_id),),
        ).fetchall()
    if not rows:
        return "🏆 <b>جدول امتیاز مأموریت‌های گروه</b>\n━━━━━━━━━━━━━━━━━━\nهنوز امتیاز مأموریتی برای اعضای ثبت‌شده وجود ندارد."
    lines = [
        "🏆 <b>جدول امتیاز مأموریت‌های گروه</b>",
        "━━━━━━━━━━━━━━━━━━",
        "رتبه‌بندی بر اساس امتیاز قابل‌استفاده است.",
    ]
    medals = ("🥇", "🥈", "🥉")
    for index, row in enumerate(rows, 1):
        name = html.escape(str(row["first_name"] or row["username"] or "عضو"))
        member_id = html.escape(str(row["user_id"]), quote=True)
        earned = int(row["earned"] or 0)
        spent = int(row["spent"] or 0)
        available = max(0, earned - spent)
        prefix = medals[index-1] if index <= 3 else f"{index}."
        lines.append(
            f'{prefix} <a href="tg://user?id={member_id}">{name}</a> '
            f"— قابل‌استفاده: <b>{available:,}</b> | کسب‌شده: {earned:,} | خرج‌شده: {spent:,}"
        )
    lines.extend(["", "🎁 هر ۱۰۰۰ امتیاز قابل‌استفاده = ۳۰ روز VIP گروه."])
    return "\n".join(lines)

def _record_daily_missions(chat_id, user_id):
    _ensure()
    today = datetime.now(TIMEZONE).date().isoformat()
    now = datetime.now(timezone.utc).isoformat()
    with connect() as db:
        row = db.execute(
            """INSERT INTO mg_daily_mission_activity
            (chat_id,user_id,activity_date,message_count) VALUES(?,?,?,1)
            ON CONFLICT(chat_id,user_id,activity_date) DO UPDATE SET
            message_count=mg_daily_mission_activity.message_count+1
            RETURNING message_count""",
            (str(chat_id), str(user_id), today),
        ).fetchone()
        count = int(row["message_count"] if hasattr(row, "keys") else row[0])
        awarded = []
        for key, target, points, title in DAILY_MISSIONS:
            if count == target:
                cursor = db.execute(
                    """INSERT OR IGNORE INTO mg_daily_mission_rewards
                    (chat_id,user_id,activity_date,mission_key,reward_points,created_at)
                    VALUES(?,?,?,?,?,?)""",
                    (str(chat_id), str(user_id), today, key, points, now),
                )
                if cursor.rowcount:
                    awarded.append((title, points))
    return count, awarded



MISSION_VIP_COST = 1000
MISSION_VIP_DAYS = 30


def _redeem_mission_points(chat_id, user_id):
    """Atomically exchange 1,000 earned group mission points for 30 group VIP days."""
    _ensure()
    now_dt = datetime.now(timezone.utc)
    now_text = now_dt.isoformat()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        earned = db.execute(
            "SELECT COALESCE(SUM(reward_points),0) AS points FROM mg_daily_mission_rewards "
            "WHERE chat_id=? AND user_id=?",
            (str(chat_id), str(user_id)),
        ).fetchone()
        spent = db.execute(
            "SELECT COALESCE(SUM(points),0) AS points FROM mg_mission_point_spends "
            "WHERE chat_id=? AND user_id=?",
            (str(chat_id), str(user_id)),
        ).fetchone()
        available = max(0, int(earned["points"] or 0) - int(spent["points"] or 0))
        if available < MISSION_VIP_COST:
            return False, available, None
        group = db.execute(
            "SELECT access_until,trial_ends_at FROM groups WHERE chat_id=?",
            (str(chat_id),),
        ).fetchone()
        if not group:
            return False, available, None
        base = now_dt
        for field in ("access_until", "trial_ends_at"):
            value = group[field]
            if value:
                try:
                    current = datetime.fromisoformat(value)
                    if current > base:
                        base = current
                except (TypeError, ValueError):
                    pass
        until = base + timedelta(days=MISSION_VIP_DAYS)
        db.execute(
            "UPDATE groups SET access_until=?,vip_renewals=vip_renewals+1 WHERE chat_id=?",
            (until.isoformat(), str(chat_id)),
        )
        db.execute(
            "INSERT INTO mg_mission_point_spends(chat_id,user_id,points,purpose,created_at) "
            "VALUES(?,?,?,?,?)",
            (str(chat_id), str(user_id), MISSION_VIP_COST, "group_vip_30_days", now_text),
        )
        return True, available - MISSION_VIP_COST, until

def _admin(bot, chat_id, uid):
    return is_group_admin(bot,chat_id,uid) is True


def _send(bot, chat_id, text, keyboard=None):
    kwargs={"parse_mode":"HTML"}
    if keyboard: kwargs["reply_markup"]={"inline_keyboard":keyboard}
    return bot.send_message(chat_id,text,**kwargs)


def _keyboard():
    return [
        [{"text":"👋 تنظیم وضعیت خوشامدگویی","callback_data":"gt:welcome"},{"text":"🚪 تنظیم وضعیت پیام خروج","callback_data":"gt:goodbye"}],
        [{"text":"✍️ ویرایش پیام خوشامد","callback_data":"gt:welcometext"},{"text":"🚪 ویرایش پیام خروج","callback_data":"gt:goodbyetext"}],
        [{"text":"📊 آمار گروه","callback_data":"gt:stats"},{"text":"📈 گزارش تصویری ویژه","callback_data":"gt:report"}],
        [{"text":"🔧 فرمان‌های اختصاصی","callback_data":"gt:aliases"},{"text":"📌 راهنمای سنجاق پیام","callback_data":"gt:pinhelp"}],
        [{"text":"🏷️ اشاره به اعضای فعال","callback_data":"gt:tag:active"}],
        [{"text":"🏷️ اشاره به همه اعضای ثبت‌شده","callback_data":"gt:tag:all"}],
        [{"text":"🛡️ اشاره به مدیران","callback_data":"gt:tag:admins"},{"text":"👑 اشاره به مالک گروه","callback_data":"gt:tag:owner"}],
        [{"text":"👤 اشاره به اعضای عادی","callback_data":"gt:tag:regular"},{"text":"🆕 اشاره به تازه‌واردها","callback_data":"gt:tag:new"}]
    ]


def _stats(chat_id):
    """Detailed group activity dashboard based only on observed bot events."""
    _ensure()
    now = datetime.now(timezone.utc)
    local_now = now.astimezone(TIMEZONE)
    with connect() as db:
        members = db.execute(
            """SELECT COUNT(*) AS n, COALESCE(SUM(message_count),0) AS total,
                      SUM(CASE WHEN last_seen>=? THEN 1 ELSE 0 END) AS active7,
                      SUM(CASE WHEN last_seen>=? THEN 1 ELSE 0 END) AS active30,
                      SUM(CASE WHEN joined_at>=? THEN 1 ELSE 0 END) AS new7
               FROM mg_group_members WHERE chat_id=?""",
            ((now - timedelta(days=7)).isoformat(),
             (now - timedelta(days=30)).isoformat(),
             (now - timedelta(days=7)).isoformat(), str(chat_id)),
        ).fetchone()
    windows = {}
    hourly = [0] * 24
    for days in (1, 7, 30):
        start = now - timedelta(days=days)
        messages, active, hours = _report_metrics(chat_id, start, now)
        windows[days] = (messages, active)
        if days == 7:
            hourly = hours
    try:
        top = _top_chatters(chat_id, now - timedelta(days=7), now, limit=5)
    except Exception:
        log.exception("Detailed group statistics ranking unavailable for %s", chat_id)
        top = []
    try:
        previous_messages, _previous_active, _ = _report_metrics(
            chat_id, now - timedelta(days=14), now - timedelta(days=7)
        )
    except Exception:
        log.exception("Previous-week statistics unavailable for %s", chat_id)
        previous_messages = 0
    current_messages = windows[7][0]
    if previous_messages:
        change = (current_messages - previous_messages) * 100.0 / previous_messages
        trend = f"{change:+.1f}٪"
        trend_label = "رشد" if change > 5 else ("کاهش" if change < -5 else "تقریباً ثابت")
    elif current_messages:
        trend, trend_label = "داده مقایسه‌ای کافی نیست", "شروع ثبت"
    else:
        trend, trend_label = "بدون داده", "نامشخص"
    peak_hour = max(range(24), key=lambda hour: hourly[hour]) if any(hourly) else None
    peak_text = f"{peak_hour:02d}:۰۰ تا {peak_hour:02d}:۵۹" if peak_hour is not None else "هنوز مشخص نیست"
    top_lines = [
        f"{'🥇' if index == 1 else '🥈' if index == 2 else '🥉' if index == 3 else '🏅'} "
        f"{html.escape(str(item.get('name') or 'عضو')[:35])} — "
        f"<b>{int(item.get('messages') or 0):,}</b> پیام"
        for index, item in enumerate(top, 1)
    ] or ["هنوز دادهٔ کافی برای رتبه‌بندی ثبت نشده است."]
    total = int(members["total"] or 0)
    count = int(members["n"] or 0)
    avg = current_messages / 7.0
    active_rate = (windows[7][1] * 100.0 / max(count, windows[7][1])) if (count or windows[7][1]) else 0.0
    return (
        "『 <b>MASIH GUARD | مرکز تحلیل گروه</b> 』\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🗓 زمان گزارش: <b>{local_now.strftime('%Y/%m/%d — %H:%M')}</b>\n"
        f"🆔 شناسه گروه: <code>{html.escape(str(chat_id))}</code>\n\n"
        "<b>👥 نمای کلی اعضا</b>\n"
        f"• اعضای ثبت‌شده در سامانه: <b>{count:,}</b>\n"
        f"• اعضای دارای فعالیت ثبت‌شده در ۷ روز: <b>{int(members['active7'] or 0):,}</b>\n"
        f"• اعضای دارای فعالیت ثبت‌شده در ۳۰ روز: <b>{int(members['active30'] or 0):,}</b>\n"
        f"• اعضای تازه‌مشاهده‌شده در ۷ روز: <b>{int(members['new7'] or 0):,}</b>\n"
        f"• نرخ فعالیت هفتگی نسبت به اعضای ثبت‌شده: <b>{active_rate:.1f}٪</b>\n\n"
        "<b>💬 عملکرد پیام‌ها</b>\n"
        f"• مجموع پیام‌های ثبت‌شده از آغاز رصد: <b>{total:,}</b>\n"
        f"• ۲۴ ساعت اخیر: <b>{windows[1][0]:,}</b> پیام از {windows[1][1]:,} عضو\n"
        f"• ۷ روز اخیر: <b>{windows[7][0]:,}</b> پیام از {windows[7][1]:,} عضو\n"
        f"• ۳۰ روز اخیر: <b>{windows[30][0]:,}</b> پیام از {windows[30][1]:,} عضو\n"
        f"• میانگین پیام روزانه در هفته اخیر: <b>{avg:.1f}</b>\n"
        f"• مقایسه با هفته قبل: <b>{html.escape(trend)}</b> — {trend_label}\n\n"
        "<b>🏆 پنج عضو برتر هفته اخیر</b>\n" + "\n".join(top_lines) + "\n\n"
        "<b>⏰ تحلیل زمان فعالیت</b>\n"
        f"• ساعت پرترافیک گروه: <b>{peak_text}</b>\n"
        f"• منطقه زمانی گزارش: <b>{html.escape(str(TIMEZONE))}</b>\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "ℹ️ گزارش بر پایه پیام‌هایی است که ربات در زمان فعال‌بودن دریافت و ثبت کرده است. "
        "اعضای خاموش یا پیام‌های زمان قطعی ربات ممکن است در آمار نباشند؛ "
        "«عضو فعال» به معنی آنلاین‌بودن لحظه‌ای نیست."
    )


def _targets(bot, chat_id, mode):
    _ensure()
    now=datetime.now(timezone.utc)
    with connect() as db:
        rows=db.execute("SELECT user_id,first_name,joined_at,last_seen FROM mg_group_members WHERE chat_id=? ORDER BY user_id ASC",(str(chat_id),)).fetchall()
    result=[]
    for row in rows:
        try: seen=datetime.fromisoformat(row["last_seen"])
        except Exception: seen=datetime.min.replace(tzinfo=timezone.utc)
        try: joined=datetime.fromisoformat(row["joined_at"]) if row["joined_at"] else None
        except Exception: joined=None
        if mode=="active" and seen < now-timedelta(days=7): continue
        if mode=="new" and (joined is None or joined < now-timedelta(days=1)): continue
        try:
            member=bot.get_chat_member(chat_id,int(row["user_id"]) if str(row["user_id"]).isdigit() else row["user_id"]) or {}
            status=member.get("status") or member.get("role") or ""
            if isinstance(status,dict): status=status.get("status") or status.get("name") or ""
            status=str(status).casefold().split(".")[-1]
        except Exception: status=""
        admin=status in ("administrator","admin","creator","owner")
        owner=status in ("creator","owner")
        if mode=="admins" and not admin: continue
        if mode=="owner" and not owner: continue
        if mode=="regular" and admin: continue
        if status in ("left","kicked","banned"): continue
        result.append((str(row["user_id"]),str(row["first_name"] or "عضو")))
    return result


def _tag(bot, chat_id, mode):
    settings = get_group_settings(chat_id)
    now = time.time()
    if now - float(settings.get("last_group_tag_at", 0) or 0) < 60:
        return "⏳ برای جلوگیری از مزاحمت، بین نوبت‌های تگ گروهی باید ۶۰ ثانیه فاصله باشد."

    snapshot_key = "tag_snapshot_" + mode
    offset_key = "tag_offset_" + mode
    snapshot = settings.get(snapshot_key)
    if not isinstance(snapshot, list) or not snapshot:
        snapshot = _targets(bot, chat_id, mode)
        if not snapshot:
            return "ℹ️ عضوی برای این دسته در فهرست مشاهده‌شده ربات پیدا نشد."
        # Keep a stable member snapshot across pages so newly active users
        # cannot shift the cursor and cause members to be skipped or repeated.
        settings[snapshot_key] = [[str(uid), str(name)] for uid, name in snapshot]
        settings[offset_key] = 0

    offset = max(0, int(settings.get(offset_key, 0) or 0))
    if offset >= len(snapshot):
        snapshot = _targets(bot, chat_id, mode)
        if not snapshot:
            settings.pop(snapshot_key, None)
            settings[offset_key] = 0
            set_group_settings(chat_id, settings)
            return "ℹ️ عضوی برای این دسته در فهرست مشاهده‌شده ربات پیدا نشد."
        snapshot = [[str(uid), str(name)] for uid, name in snapshot]
        settings[snapshot_key] = snapshot
        offset = 0

    batch = snapshot[offset:offset + 30]
    tags = [
        f'<a href="tg://user?id={html.escape(str(uid), quote=True)}">{html.escape(str(name)[:48])}</a>'
        for uid, name in batch
    ]
    text = "🏷️ <b>اشاره به اعضا</b>\n" + "، ".join(tags)
    try:
        result = _send(bot, chat_id, text)
        if result is False or result is None:
            raise RuntimeError("Tag message was not confirmed by the chat API")
    except Exception:
        log.exception("Group member tag delivery failed (chat_id=%s, mode=%s)", chat_id, mode)
        return "⚠️ ارسال تگ‌ها تأیید نشد؛ فهرست و نوبت ارسال حفظ شد تا اعضا جا نیفتند."

    next_offset = offset + len(batch)
    remaining = max(0, len(snapshot) - next_offset)
    if remaining:
        settings[offset_key] = next_offset
    else:
        settings.pop(snapshot_key, None)
        settings[offset_key] = 0
    settings["last_group_tag_at"] = now
    set_group_settings(chat_id, settings)
    return (
        f"✅ به {len(batch)} نفر از {len(snapshot)} عضو ثبت‌شده اشاره شد."
        + (f"\n➡️ برای ادامه تگ {remaining} عضو بعدی، همین گزینه را پس از ۶۰ ثانیه دوباره بزن." if remaining else "")
    )

INACTIVITY_ALLOWED_DAYS = (7, 14, 30, 60, 90)


def _inactivity_report(chat_id, days=7):
    """Report observed members whose last recorded message is older than days."""
    _ensure()
    days = int(days)
    if days not in INACTIVITY_ALLOWED_DAYS:
        raise ValueError("Unsupported inactivity window")
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=days)).isoformat()
    with connect() as db:
        rows = db.execute(
            """SELECT user_id,first_name,username,last_seen
               FROM mg_group_members
               WHERE chat_id=? AND last_seen<?
               ORDER BY last_seen ASC,user_id ASC LIMIT 30""",
            (str(chat_id), cutoff),
        ).fetchall()
        total = db.execute(
            "SELECT COUNT(*) AS n FROM mg_group_members WHERE chat_id=? AND last_seen<?",
            (str(chat_id), cutoff),
        ).fetchone()
    lines = [
        f"⏳ <b>گزارش کم‌فعالیتی اعضا | {days} روز</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"👥 اعضای دارای آخرین پیام قدیمی‌تر از بازه: <b>{int(total['n'] or 0)}</b>",
        "این گزارش فقط بر اساس پیام‌هایی است که ربات از زمان فعال‌بودن خود ثبت کرده است.",
        "",
    ]
    if not rows:
        lines.append("✅ موردی در داده‌های ثبت‌شده پیدا نشد.")
    else:
        for index, row in enumerate(rows, 1):
            name = html.escape(str(row["first_name"] or row["username"] or "عضو")[:48])
            uid = html.escape(str(row["user_id"]), quote=True)
            try:
                seen = datetime.fromisoformat(str(row["last_seen"])).astimezone(TIMEZONE)
                seen_text = seen.strftime("%Y/%m/%d %H:%M")
            except (TypeError, ValueError, OverflowError):
                seen_text = "نامشخص"
            lines.append(f'{index}. <a href="tg://user?id={uid}">{name}</a> — آخرین پیام ثبت‌شده: <b>{html.escape(seen_text)}</b>')
        if int(total["n"] or 0) > len(rows):
            lines.append(f"… و {int(total['n']) - len(rows)} عضو دیگر؛ برای جلوگیری از طولانی‌شدن گزارش فقط ۳۰ مورد نمایش داده شد.")
    lines.extend(["", "🔒 این فهرست به معنی اطلاع از آنلاین‌بودن یا عضویت فعلی افراد نیست."])
    return "\n".join(lines)


def _inactivity_setting_text(chat_id):
    settings = get_group_settings(chat_id)
    enabled = bool(settings.get("mg_inactivity_alert_enabled", False))
    days = int(settings.get("mg_inactivity_days", 7) or 7)
    return (
        "⚙️ <b>وضعیت هشدار کم‌فعالیتی</b>\n"
        f"وضعیت: <b>{'روشن' if enabled else 'خاموش'}</b>\n"
        f"بازه بررسی: <b>{days} روز</b>\n"
        "گزارش با فرمان «گزارش کم‌فعال‌ها» و فقط به درخواست مدیر ساخته می‌شود."
    )


def _activity_leaderboard(chat_id, days):
    """Rank members by real message events in a rolling activity window."""
    days = int(days)
    if days not in (1, 7, 30):
        raise ValueError("Unsupported activity window")
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    try:
        messages, active, _hourly = _report_metrics(chat_id, start, end)
        top = _top_chatters(chat_id, start, end, limit=10)
    except Exception:
        log.exception("Activity leaderboard unavailable for %s (%s days)", chat_id, days)
        return "⚠️ گزارش رتبه‌بندی در حال حاضر در دسترس نیست؛ خطای فنی ثبت شد."
    title = {1: "روزانه", 7: "هفتگی", 30: "ماهانه"}[days]
    lines = [
        f"🏆 <b>رتبه‌بندی فعالیت {title} گروه</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"💬 پیام‌های ثبت‌شده: <b>{int(messages):,}</b>",
        f"🟢 اعضای فعال: <b>{int(active):,}</b>",
        "",
    ]
    medals = ("🥇", "🥈", "🥉")
    if not top:
        lines.append("در این بازه هنوز فعالیتی ثبت نشده است.")
    else:
        for index, item in enumerate(top, 1):
            name = html.escape(str(item.get("name") or "عضو")[:48])
            count = int(item.get("messages") or 0)
            prefix = medals[index - 1] if index <= 3 else f"{index}."
            lines.append(f"{prefix} {name} — <b>{count:,}</b> پیام")
    lines.extend(["", "ℹ️ رتبه‌بندی فقط بر اساس پیام‌های یکتای ثبت‌شده در همین گروه است."])
    return "\n".join(lines)


def _level_snapshot(chat_id, user_id):
    """Return deterministic group activity rank and profile data."""
    _ensure()
    with connect() as db:
        row = db.execute(
            "SELECT user_id,first_name,username,message_count,last_seen FROM mg_group_members WHERE chat_id=? AND user_id=?",
            (str(chat_id), str(user_id)),
        ).fetchone()
        count = int(row["message_count"] or 0) if row else 0
        last_seen = str(row["last_seen"] or "") if row else ""
        ahead = db.execute(
            "SELECT COUNT(*) AS n FROM mg_group_members WHERE chat_id=? AND "
            "(message_count>? OR (message_count=? AND "
            "(last_seen>? OR (last_seen=? AND user_id<?))))",
            (str(chat_id), count, count, last_seen, last_seen, str(user_id)),
        ).fetchone()
        total = db.execute("SELECT COUNT(*) AS n FROM mg_group_members WHERE chat_id=?", (str(chat_id),)).fetchone()
    return {
        "count": count, "level": count // 30, "progress": count % 30,
        "rank": int(ahead["n"] or 0) + 1,
        "members": int(total["n"] or 0),
        "name": str(row["first_name"] or row["username"] or "عضو") if row else "عضو",
        "username": str(row["username"] or "") if row else "",
        "last_seen": last_seen,
        "registered": bool(row),
    }


def _level_text(chat_id, user_id):
    info = _level_snapshot(chat_id, user_id)
    remaining = 30 - info["progress"] if info["progress"] else 30
    lines = [
        "🏅 <b>پروفایل فعالیت شما</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"👤 عضو: <b>{html.escape(info['name'])}</b>",
    ]
    if info.get("registered"):
        lines.append(f"🔖 شناسه کاربری: <code>{html.escape(str(user_id))}</code>")
    if info.get("username"):
        lines.append(f"🔗 نام کاربری: @{html.escape(info['username'])}")
    lines.extend([
        f"⭐ سطح فعالیت: <b>{info['level']}</b>",
        f"💬 پیام‌های معتبر: <b>{info['count']}</b>",
        f"📈 پیشرفت سطح بعدی: <b>{info['progress']}/۳۰</b>",
        f"🎯 پیام تا سطح بعد: <b>{remaining}</b>",
        f"🏆 رتبه در این گروه: <b>{info['rank']} از {max(1, info['members'])}</b>",
        "هر ۳۰ پیام یکتای ثبت‌شده، یک سطح فعالیت اضافه می‌کند.",
    ])
    return "\n".join(lines)


def _level_leaderboard(chat_id, limit=10):
    _ensure()
    with connect() as db:
        rows = db.execute(
            "SELECT user_id,first_name,username,message_count FROM mg_group_members "
            "WHERE chat_id=? ORDER BY message_count DESC,last_seen DESC,user_id ASC LIMIT ?",
            (str(chat_id), int(limit)),
        ).fetchall()
    if not rows:
        return "هنوز فعالیتی برای رتبه‌بندی این گروه ثبت نشده است."
    lines = ["🏆 <b>جدول برترین اعضای فعال</b>", "━━━━━━━━━━━━━━━━━━"]
    medals = ("🥇", "🥈", "🥉")
    for index, row in enumerate(rows, 1):
        name = str(row["first_name"] or row["username"] or "عضو")
        count = int(row["message_count"] or 0)
        lines.append(
            f"{medals[index-1] if index <= 3 else str(index)+'.'} "
            f"{html.escape(name)} — لِول <b>{count // 30}</b> | {count} پیام"
        )
    return "\n".join(lines)


def handle_group_tools_message(bot, message):
    chat=message.get("chat") or {}
    if chat.get("type") not in GROUP_TYPES: return False
    raw_text=str(message.get("text") or "").strip()
    text=raw_text.casefold().replace("ي","ی").replace("ك","ک")
    # Level/profile queries are available to all members; management actions remain admin-only.
    leaderboard_commands = {
        "جدول لول", "جدول فعالیت", "رتبه‌بندی فعالیت", "رتبه بندی فعالیت",
        "رتبه بندی لول", "رتبه‌بندی لول", "رتبه‌بندی", "رتبه بندی",
        "برترین اعضا", "جدول سطح", "رتبه گروه",
    }
    profile_commands = {"لول", "سطح", "لول من", "سطح من", "رتبه من", "پروفایل", "پروفایل من", "آمار فعالیت من"}
    mission_commands = {"ماموریت", "ماموریت روزانه", "ماموریت‌های روزانه", "ماموریت های روزانه", "جوایز من", "امتیاز من"}
    redeem_commands = {"خرید اشتراک با امتیاز", "اشتراک رایگان", "تمدید اشتراک با امتیاز"}
    mission_rank_commands = {"رتبه‌بندی مأموریت", "رتبه بندی مأموریت", "جدول امتیاز مأموریت", "برترین مأموریت‌ها", "برترین ماموریت‌ها"}
    inactivity_report_commands = {"گزارش کم‌فعال‌ها", "گزارش کم فعال‌ها", "گزارش اعضای کم‌فعال", "گزارش اعضای کم فعال"}
    inactivity_enable_commands = {"تنظیم هشدار فعالیت", "روشن کردن هشدار فعالیت", "فعال‌سازی هشدار فعالیت"}
    inactivity_disable_commands = {"خاموشی هشدار فعالیت", "خاموش کردن هشدار فعالیت", "غیرفعال‌سازی هشدار فعالیت"}
    inactivity_status_commands = {"وضعیت هشدار فعالیت", "تنظیمات هشدار فعالیت"}
    activity_rank_commands = {
        "رتبه روزانه فعالیت": 1, "رتبه‌بندی روزانه فعالیت": 1, "رتبه بندی روزانه فعالیت": 1,
        "رتبه هفتگی فعالیت": 7, "رتبه‌بندی هفتگی فعالیت": 7, "رتبه بندی هفتگی فعالیت": 7,
        "رتبه ماهانه فعالیت": 30, "رتبه‌بندی ماهانه فعالیت": 30, "رتبه بندی ماهانه فعالیت": 30,
    }
    level_commands = leaderboard_commands | profile_commands
    sender = message.get("from") or message.get("from_user") or {}
    uid = sender.get("id")
    # Read-only group statistics are available to every member by the short command.
    if text in {"آمار", "امار", "آمار گروه", "امار گروه", "آمار گپ", "امار گپ"}:
        try:
            send_group_stats_report(bot, chat.get("id"))
        except Exception:
            log.exception("Reference-style group report failed for chat %s", chat.get("id"))
            _send(bot, chat.get("id"), "⚠️ گزارش تصویری آماده نشد؛ خطا ثبت شد و داده‌های گروه تغییر نکرد.")
        return True
    tag_commands = {"تگ فعال": "active", "تگ اعضای فعال": "active", "تگ همه": "all", "تگ همه اعضا": "all", "تگ مدیران": "admins"}
    if text in tag_commands:
        if uid is None or not _admin(bot, chat.get("id"), uid):
            _send(bot, chat.get("id"), "⛔ اجرای تگ گروهی فقط برای مدیر تأییدشده همین گروه مجاز است.")
        else:
            _send(bot, chat.get("id"), _tag(bot, chat.get("id"), tag_commands[text]))
        return True
    if text in inactivity_status_commands:
        if uid is None or not _admin(bot, chat.get("id"), uid):
            _send(bot, chat.get("id"), "⛔ مشاهده تنظیمات هشدار فقط برای مدیران گروه مجاز است.")
        else:
            _send(bot, chat.get("id"), _inactivity_setting_text(chat.get("id")))
        return True
    if text in inactivity_enable_commands or text in inactivity_disable_commands:
        if uid is None or not _admin(bot, chat.get("id"), uid):
            _send(bot, chat.get("id"), "⛔ تغییر تنظیم هشدار فقط برای مدیران گروه مجاز است.")
        else:
            settings = get_group_settings(chat.get("id"))
            if text in inactivity_enable_commands:
                settings["mg_inactivity_alert_enabled"] = True
                settings.setdefault("mg_inactivity_days", 7)
                set_group_settings(chat.get("id"), settings)
                _send(bot, chat.get("id"), "✅ هشدار کم‌فعالیتی روشن شد. گزارش‌گیری با فرمان مدیر «گزارش کم‌فعال‌ها» انجام می‌شود.\\nبرای تعیین بازه از «تنظیم هشدار فعالیت ۱۴» استفاده کن.")
            else:
                settings["mg_inactivity_alert_enabled"] = False
                set_group_settings(chat.get("id"), settings)
                _send(bot, chat.get("id"), "🔕 هشدار کم‌فعالیتی خاموش شد.")
        return True
    if text.startswith("تنظیم هشدار فعالیت "):
        if uid is None or not _admin(bot, chat.get("id"), uid):
            _send(bot, chat.get("id"), "⛔ تغییر تنظیم هشدار فقط برای مدیران گروه مجاز است.")
        else:
            raw_days = text.rsplit(" ", 1)[-1]
            digit_map = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
            try:
                days = int(raw_days.translate(digit_map))
            except ValueError:
                days = 0
            if days not in INACTIVITY_ALLOWED_DAYS:
                _send(bot, chat.get("id"), "⚠️ بازه مجاز: ۷، ۱۴، ۳۰، ۶۰ یا ۹۰ روز.")
            else:
                settings = get_group_settings(chat.get("id"))
                settings["mg_inactivity_days"] = days
                set_group_settings(chat.get("id"), settings)
                _send(bot, chat.get("id"), f"✅ بازه بررسی کم‌فعالیتی روی <b>{str(days).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))}</b> روز تنظیم شد.")
        return True
    if text in inactivity_report_commands:
        if uid is None or not _admin(bot, chat.get("id"), uid):
            _send(bot, chat.get("id"), "⛔ گزارش کم‌فعال‌ها فقط برای مدیران گروه مجاز است.")
        else:
            settings = get_group_settings(chat.get("id"))
            if not settings.get("mg_inactivity_alert_enabled", False):
                _send(bot, chat.get("id"), "🔕 هشدار کم‌فعالیتی خاموش است؛ ابتدا «تنظیم هشدار فعالیت» را بفرست.")
            else:
                days = int(settings.get("mg_inactivity_days", 7) or 7)
                _send(bot, chat.get("id"), _inactivity_report(chat.get("id"), days))
        return True
    if text in activity_rank_commands:
        _send(bot, chat.get("id"), _activity_leaderboard(chat.get("id"), activity_rank_commands[text]))
        return True
    if text in mission_rank_commands:
        _send(bot, chat.get("id"), _mission_leaderboard(chat.get("id")))
        return True
    if text in redeem_commands:
        if uid is None:
            return True
        if not _admin(bot, chat.get("id"), uid):
            _send(bot, chat.get("id"), "⛔ فقط مدیر تأییدشده گروه می‌تواند امتیازهایش را برای فعال‌سازی اشتراک همین گروه خرج کند.")
            return True
        ok, remaining, until = _redeem_mission_points(chat.get("id"), uid)
        if not ok:
            _send(
                bot, chat.get("id"),
                f"💎 امتیاز کافی نیست یا گروه ثبت نشده است.\n"
                f"امتیاز قابل‌استفاده شما: <b>{remaining:,}</b>\n"
                f"هزینه اشتراک ۳۰ روزه: <b>{MISSION_VIP_COST:,}</b> امتیاز.",
            )
            return True
        _send(
            bot, chat.get("id"),
            "👑 <b>اشتراک رایگان گروه فعال شد!</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "مدت: <b>۳۰ روز</b>\n"
            "هزینه: <b>۱۰۰۰ امتیاز مأموریت</b>\n"
            f"امتیاز باقی‌مانده شما: <b>{remaining:,}</b>\n"
            f"اعتبار تا: <b>{until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}</b>\n"
            "این امتیازها فقط یک‌بار کسر شده‌اند و در سابقه ثبت شدند.",
        )
        return True
    if text in mission_commands:
        if uid is not None:
            _send(bot, chat.get("id"), _daily_mission_text(chat.get("id"), uid))
        return True
    if text in level_commands:
        if text in leaderboard_commands:
            _send(bot, chat.get("id"), _level_leaderboard(chat.get("id")))
        else:
            reply = message.get("reply_to_message") or {}
            target = reply.get("from") or reply.get("from_user") or {}
            target_id = target.get("id") if target.get("id") is not None else uid
            if target_id is not None:
                _send(bot, chat.get("id"), _level_text(chat.get("id"), target_id))
        return True
    # Bare «پنل» belongs to the main bot panel; group tools open only via explicit group-panel commands.
    actions={"پنل گروه","پنل مدیریت گروه","/gpanel","آمار","امار","آمار گروه","آمار گپ","/gstats","پین","سنجاق","/pin","برداشتن پین","حذف پین","/unpin","خوشامد پیش‌فرض","خوشامد پیشفرض","پیش‌نمایش خوشامد"}
    custom_welcome = text.startswith("تنظیم خوشامد ")
    custom_goodbye = text.startswith("تنظیم خداحافظی ")
    if text not in actions and not custom_welcome and not custom_goodbye and text not in ("خداحافظ پیش‌فرض","خداحافظ پیشفرض","پیش‌نمایش خداحافظی"): return False
    sender=message.get("from") or message.get("from_user") or {}
    uid=sender.get("id"); chat_id=chat.get("id")
    if uid is None or not _admin(bot,chat_id,uid):
        _send(bot,chat_id,"⛔ فقط مدیران تأییدشده و مالک همین گروه مجاز به استفاده از این فرمان هستند.")
        return True
    if custom_welcome or custom_goodbye:
        prefix = "تنظیم خوشامد " if custom_welcome else "تنظیم خداحافظی "
        template = raw_text[len(prefix):].strip()
        if not template or len(template) > 1500:
            _send(bot,chat_id,"متن پیام باید بین ۱ تا ۱۵۰۰ نویسه باشد. برای مشاهده فهرست متغیرهای قابل استفاده، راهنمای متن را در پنل مدیریت گروه باز کنید.")
            return True
        settings = get_group_settings(chat_id)
        settings["welcome_text" if custom_welcome else "goodbye_text"] = template
        set_group_settings(chat_id,settings)
        _send(bot,chat_id,"✅ <b>متن اختصاصی با موفقیت ذخیره شد.</b>\nاین قالب از رویداد بعدی ورود یا خروج اعضا اعمال خواهد شد.")
    elif text in ("خوشامد پیش‌فرض","خوشامد پیشفرض","خداحافظ پیش‌فرض","خداحافظ پیشفرض"):
        settings = get_group_settings(chat_id)
        settings.pop("welcome_text" if text.startswith("خوشامد") else "goodbye_text",None)
        set_group_settings(chat_id,settings)
        _send(bot,chat_id,"✅ قالب پیام با موفقیت به متن پیش‌فرض سامانه بازگردانده شد.")
    elif text == "پیش‌نمایش خداحافظی":
        settings = get_group_settings(chat_id)
        sample = {"id": uid, "first_name": str(sender.get("first_name") or "مدیر")}
        _send(bot,chat_id,_goodbye_html(chat,sample,settings,message))
    elif text == "پیش‌نمایش خوشامد":
        settings = get_group_settings(chat_id)
        sample = {"id": uid, "first_name": str(sender.get("first_name") or "مدیر")}
        _send(bot,chat_id,_welcome_html(chat,sample,settings,message))
    elif text in ("پنل","پنل گروه","پنل مدیریت گروه","/gpanel"):
        _send(bot,chat_id,"🛡️ <b>میزکار مدیریت گروه | پنل مدیریت گروه MASIH GUARD</b>\n━━━━━━━━━━━━━━━━━━━━\nاین بخش برای مالک و مدیران تأییدشده همین گروه در دسترس است.",_keyboard())
    elif text in ("آمار گروه","آمار گپ","/gstats"):
        _send(bot,chat_id,_stats(chat_id))
    elif text in ("پین","سنجاق","/pin"):
        reply=message.get("reply_to_message") or message.get("reply_to") or {}
        mid=reply.get("message_id") or reply.get("id")
        if mid is None: _send(bot,chat_id,"برای سنجاق‌کردن پیام، ابتدا به همان پیام پاسخ دهید و سپس فرمان «پین» را ارسال کنید.")
        else:
            try: bot.pin_chat_message(chat_id,mid,disable_notification=True); _send(bot,chat_id,"📌 پیام موردنظر با موفقیت در گروه سنجاق شد.")
            except Exception: _send(bot,chat_id,"⚠️ سنجاق پیام انجام نشد. مجوز «سنجاق پیام‌ها» و وضعیت مدیریتی ربات را بررسی کنید.")
    else:
        reply=message.get("reply_to_message") or message.get("reply_to") or {}
        mid=reply.get("message_id") or reply.get("id")
        try: bot.unpin_chat_message(chat_id,mid); _send(bot,chat_id,"📌 سنجاق پیام با موفقیت برداشته شد.")
        except Exception: _send(bot,chat_id,"⚠️ برداشتن سنجاق انجام نشد. وجود پیام سنجاق‌شده و مجوز مدیریتی ربات را بررسی کنید.")
    return True


def handle_group_tools_callback(bot, callback):
    data=str(callback.get("data") or "")
    if not data.startswith("gt:"): return False
    message=callback.get("message") or {}; chat=message.get("chat") or {}
    actor=callback.get("from") or callback.get("from_user") or {}
    chat_id=chat.get("id"); uid=actor.get("id")
    callback_id=callback.get("id") or callback.get("callback_query_id")
    if chat.get("type") not in GROUP_TYPES or uid is None or not _admin(bot,chat_id,uid):
        if callback_id:
            try: bot.answer_callback(callback_id,"⛔ فقط مدیران و مالک همین گروه مجازند.",show_alert=True)
            except Exception: pass
        return True
    if callback_id:
        try: bot.answer_callback(callback_id)
        except Exception: pass
    action=data[3:]; settings=get_group_settings(chat_id)
    if action in ("welcome","goodbye"):
        key="welcome_enabled" if action=="welcome" else "goodbye_enabled"
        settings[key]=not settings.get(key,True); set_group_settings(chat_id,settings)
        label="خوشامدگویی" if action=="welcome" else "خداحافظی"
        _send(bot,chat_id,f"✅ {label} اکنون <b>{'روشن' if settings[key] else 'خاموش'}</b> است.")
    elif action=="stats": _send(bot,chat_id,_stats(chat_id))
    elif action=="aliases": _send(bot,chat_id,alias_list_text(chat_id))
    elif action=="report":
        if not group_vip_active(chat_id):
            _send(bot,chat_id,"👑 گزارش تصویری روزانه از امکانات اشتراک ویژه است؛ در حال حاضر برای این گروه اشتراک ویژه فعالی ثبت نشده است.")
        else:
            try:
                send_daily_group_report(bot,chat_id,mark_sent=False)
            except Exception:
                _send(bot,chat_id,"⚠️ تولید یا ارسال گزارش با خطا روبه‌رو شد. رخداد فنی ثبت شده و برای جلوگیری از نمایش اطلاعات نادرست، گزارشی ارسال نشد.")
    elif action=="welcometext":
        _send(bot,chat_id,"👋 <b>مدیریت متن خوشامد</b>\nفرمان: <code>تنظیم خوشامد متن دلخواه</code>\nمتغیرها: <code>{name}</code> منشن و نام عضو، <code>{group}</code> نام گروه، <code>{time}</code> ساعت، <code>{date}</code> تاریخ، <code>{weekday}</code> روز هفته، <code>{week}</code> شماره هفته، <code>{username}</code> نام کاربری، <code>{id}</code> شناسه عضو، <code>{group_id}</code> شناسه گروه.\nبازنشانی: <code>خوشامد پیش‌فرض</code> | پیش‌نمایش: <code>پیش‌نمایش خوشامد</code>")
    elif action=="goodbyetext":
        _send(bot,chat_id,"🚪 <b>مدیریت متن خداحافظی</b>\nفرمان: <code>تنظیم خداحافظی متن دلخواه</code>\nمتغیرها: <code>{name}</code>، <code>{group}</code>، <code>{time}</code>، <code>{date}</code>، <code>{weekday}</code>، <code>{week}</code>، <code>{id}</code>.\nبازنشانی: <code>خداحافظ پیش‌فرض</code> | پیش‌نمایش: <code>پیش‌نمایش خداحافظی</code>")
    elif action=="pinhelp": _send(bot,chat_id,"📌 برای پین: روی پیام ریپلای کن و «پین» بفرست.\nبرای برداشتن سنجاق: «برداشتن پین»")
    elif action.startswith("tag:"):
        mode=action.split(":",1)[1]
        if mode not in ("active","all","admins","owner","regular","new"): _send(bot,chat_id,"درخواست نامعتبر است.")
        else: _send(bot,chat_id,_tag(bot,chat_id,mode))
    return True
