"""Operational VIP group features: message analytics, daily report cards and custom moderation aliases.

The module deliberately derives every metric from observed Bale updates. It never
fabricates member totals or backfills activity that the bot did not receive.
"""
import html
import logging
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from config import TIMEZONE
from database import connect, get_group_settings, set_group_settings

log = logging.getLogger("masih-advanced-groups")
GROUP_TYPES = ("group", "supergroup")
ALIAS_COMMANDS = {
    "ban": ("بن", "بن کن", "/ban"),
    "unban": ("آن‌بن", "رفع بن", "/unban"),
    "mute": ("سکوت", "ساکت کن", "/mute"),
    "unmute": ("رفع سکوت", "آزاد کن", "/unmute"),
}
MAX_ALIAS_LENGTH = 10
MIN_ALIAS_LENGTH = 3


def _ensure():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mg_group_message_events(
            chat_id TEXT NOT NULL,
            message_id TEXT NOT NULL,
            user_id TEXT NOT NULL DEFAULT '',
            event_at TEXT NOT NULL,
            PRIMARY KEY(chat_id,message_id)
        );
        CREATE INDEX IF NOT EXISTS idx_mg_group_events_time
            ON mg_group_message_events(chat_id,event_at);
        CREATE TABLE IF NOT EXISTS mg_daily_group_reports(
            chat_id TEXT NOT NULL,
            report_date TEXT NOT NULL,
            sent_at TEXT NOT NULL,
            PRIMARY KEY(chat_id,report_date)
        );
        CREATE TABLE IF NOT EXISTS mg_group_members(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL, first_name TEXT NOT NULL DEFAULT '',
            username TEXT NOT NULL DEFAULT '', joined_at TEXT, last_seen TEXT NOT NULL,
            message_count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(chat_id,user_id)
        );
        """)


def record_message_event(message):
    chat = message.get("chat") or {}
    sender = message.get("from") or message.get("from_user") or {}
    if chat.get("type") not in GROUP_TYPES or sender.get("is_bot"):
        return False
    chat_id = chat.get("id")
    message_id = message.get("message_id") or message.get("id")
    if chat_id is None or message_id is None:
        return False
    raw_date = message.get("date")
    try:
        event_at = datetime.fromtimestamp(float(raw_date), timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        event_at = datetime.now(timezone.utc)
    _ensure()
    with connect() as db:
        cur = db.execute(
            "INSERT OR IGNORE INTO mg_group_message_events(chat_id,message_id,user_id,event_at) VALUES(?,?,?,?)",
            (str(chat_id), str(message_id), str(sender.get("id") or ""), event_at.isoformat()),
        )
        # Keep a bounded retention window; older rows cannot contribute to rolling analytics.
        cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
        db.execute("DELETE FROM mg_group_message_events WHERE event_at < ?", (cutoff,))
        return cur.rowcount == 1


def group_vip_active(chat_id, now=None):
    now = now or datetime.now(timezone.utc)
    with connect() as db:
        row = db.execute("SELECT access_until FROM groups WHERE chat_id=?", (str(chat_id),)).fetchone()
    if not row or not row["access_until"]:
        return False
    try:
        return datetime.fromisoformat(row["access_until"]) > now
    except (TypeError, ValueError):
        return False


def alias_limit(chat_id):
    if not group_vip_active(chat_id):
        return 1
    with connect() as db:
        row = db.execute("SELECT vip_renewals FROM groups WHERE chat_id=?", (str(chat_id),)).fetchone()
    return 8 if row and int(row["vip_renewals"] or 0) >= 3 else 5


def get_aliases(chat_id):
    settings = get_group_settings(chat_id)
    raw = settings.get("custom_moderation_aliases", {})
    if not isinstance(raw, dict):
        return {}
    result = {}
    for command in ALIAS_COMMANDS:
        values = raw.get(command, [])
        if isinstance(values, list):
            result[command] = [str(x) for x in values if isinstance(x, str)]
        else:
            result[command] = []
    return result


def _normal(value):
    return " ".join(str(value or "").strip().casefold().replace("ي", "ی").replace("ك", "ک").split())


def add_alias(chat_id, command, alias):
    command = str(command or "").strip().lower()
    alias = str(alias or "").strip()
    normalized = _normal(alias)
    if command not in ALIAS_COMMANDS:
        return False, "فرمان انتخاب‌شده معتبر نیست."
    if len(alias) < MIN_ALIAS_LENGTH or len(alias) > MAX_ALIAS_LENGTH:
        return False, "نام دلخواه باید بین ۳ تا ۱۰ نویسه باشد."
    if alias.startswith("/") or any(ch in alias for ch in "\n\r"):
        return False, "نام دلخواه فقط یک عبارت متنی کوتاه باشد؛ فرمان اسلش‌دار پذیرفته نیست."
    aliases = get_aliases(chat_id)
    if any(_normal(x) == normalized for values in aliases.values() for x in values):
        return False, "این نام قبلاً برای یکی از فرمان‌ها ثبت شده است."
    total_aliases = sum(len(values) for values in aliases.values())
    if total_aliases >= alias_limit(chat_id):
        return False, f"سقف این گروه {alias_limit(chat_id)} نام سفارشی در مجموع همه فرمان‌هاست. برای ظرفیت بیشتر اشتراک VIP گروه لازم است."
    aliases[command].append(alias)
    settings = get_group_settings(chat_id)
    settings["custom_moderation_aliases"] = aliases
    set_group_settings(chat_id, settings)
    return True, f"نام «{html.escape(alias)}» برای فرمان {html.escape(ALIAS_COMMANDS[command][0])} ذخیره شد."


def remove_alias(chat_id, command, alias):
    command = str(command or "").strip().lower()
    if command not in ALIAS_COMMANDS:
        return False, "فرمان انتخاب‌شده معتبر نیست."
    aliases = get_aliases(chat_id)
    before = len(aliases[command])
    aliases[command] = [x for x in aliases[command] if _normal(x) != _normal(alias)]
    if len(aliases[command]) == before:
        return False, "این نام سفارشی در این فرمان ثبت نشده است."
    settings = get_group_settings(chat_id)
    settings["custom_moderation_aliases"] = aliases
    set_group_settings(chat_id, settings)
    return True, "نام سفارشی حذف شد؛ فرمان اصلی همچنان فعال است."


def resolve_custom_alias(chat_id, text):
    normalized = _normal(text)
    for command, aliases in get_aliases(chat_id).items():
        if any(_normal(alias) == normalized for alias in aliases):
            return command
    return None


def alias_list_text(chat_id):
    aliases = get_aliases(chat_id)
    lines = [
        "🔧 <b>نام‌های سفارشی دستورات مدیریتی</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"ظرفیت این گروه: <b>{alias_limit(chat_id)}</b> نام در مجموع همه فرمان‌ها",
    ]
    for command, defaults in ALIAS_COMMANDS.items():
        values = aliases[command]
        lines.append(f"\n<b>{html.escape(defaults[0])}</b>: " + ("، ".join(html.escape(x) for x in values) if values else "نام سفارشی ندارد"))
    lines += [
        "",
        "افزودن: <code>افزودن نام بن نام‌دلخواه</code>",
        "<code>افزودن نام آنبن نام‌دلخواه</code>",
        "<code>افزودن نام سکوت نام‌دلخواه</code>",
        "<code>افزودن نام رفع‌سکوت نام‌دلخواه</code>",
        "حذف: <code>حذف نام بن نام‌دلخواه</code> (برای سایر فرمان‌ها نیز همین الگو)",
        "فهرست: <code>فهرست نام‌های سفارشی</code>",
        "نام‌ها ۳ تا ۱۰ نویسه‌اند و با دستورات اصلی تداخل ندارند.",
    ]
    return "\n".join(lines)


def handle_alias_admin_command(bot, message):
    chat = message.get("chat") or {}
    sender = message.get("from") or message.get("from_user") or {}
    if chat.get("type") not in GROUP_TYPES:
        return False
    raw = str(message.get("text") or "").strip()
    normalized = _normal(raw)
    if not (normalized.startswith("افزودن نام ") or normalized.startswith("حذف نام ") or normalized in ("فهرست نام‌های سفارشی", "فهرست نام های سفارشی")):
        return False
    from moderation_service import is_group_admin
    chat_id, uid = chat.get("id"), sender.get("id")
    if uid is None or is_group_admin(bot, chat_id, uid) is not True:
        bot.send_message(chat_id, "⛔ فقط مدیر تأییدشده همین گروه می‌تواند نام دستورات را تغییر دهد.")
        return True
    if normalized.startswith("فهرست"):
        bot.send_message(chat_id, alias_list_text(chat_id), parse_mode="HTML")
        return True
    match = re.fullmatch(
        r"(افزودن|حذف)\s+نام\s+(بن|آنبن|آن‌بن|آن بن|سکوت|رفع سکوت|رفع‌سکوت)\s+(.+)",
        raw,
        flags=re.IGNORECASE,
    )
    if not match:
        bot.send_message(chat_id, "فرمت: افزودن نام بن عبارت یا حذف نام رفع سکوت عبارت")
        return True
    verb, key, alias = match.group(1), _normal(match.group(2)), match.group(3).strip()
    command_map = {
        "بن": "ban", "آنبن": "unban", "آن‌بن": "unban", "آن بن": "unban",
        "سکوت": "mute", "رفع‌سکوت": "unmute", "رفع سکوت": "unmute",
    }
    command = command_map.get(key)
    if not command:
        bot.send_message(chat_id, "فرمان باید یکی از این‌ها باشد: بن، آنبن، سکوت یا رفع‌سکوت.")
        return True
    ok, result = (add_alias if verb == "افزودن" else remove_alias)(chat_id, command, alias)
    bot.send_message(chat_id, ("✅ " if ok else "⚠️ ") + result, parse_mode="HTML")
    return True



def _group_title(chat_id):
    with connect() as db:
        row = db.execute("SELECT title FROM groups WHERE chat_id=?", (str(chat_id),)).fetchone()
    return str(row["title"] or "گروه بدون نام") if row else "گروه بدون نام"


def _report_metrics(chat_id, start_utc, end_utc):
    with connect() as db:
        row = db.execute("""
            SELECT COUNT(*) AS messages,
                   COUNT(DISTINCT user_id) AS active_users
            FROM mg_group_message_events
            WHERE chat_id=? AND event_at>=? AND event_at<?
        """, (str(chat_id), start_utc.isoformat(), end_utc.isoformat())).fetchone()
    # Convert individual event timestamps to the configured local timezone for DST-safe hourly buckets.
    with connect() as db:
        rows = db.execute("""
            SELECT event_at FROM mg_group_message_events
            WHERE chat_id=? AND event_at>=? AND event_at<?
        """, (str(chat_id), start_utc.isoformat(), end_utc.isoformat())).fetchall()
    counts = [0] * 24
    for item in rows:
        try:
            hour = datetime.fromisoformat(item["event_at"]).astimezone(TIMEZONE).hour
            counts[hour] += 1
        except Exception:
            continue
    return int(row["messages"] or 0), int(row["active_users"] or 0), counts


def _top_chatters(chat_id, start_utc, end_utc, limit=3):
    """Return the most active observed members within the exact report window."""
    with connect() as db:
        rows = db.execute("""
            SELECT e.user_id, COUNT(*) AS messages,
                   COALESCE(NULLIF(m.first_name, ''), NULLIF(m.username, ''), 'عضو') AS display_name,
                   m.username
            FROM mg_group_message_events AS e
            LEFT JOIN mg_group_members AS m
              ON m.chat_id=e.chat_id AND m.user_id=e.user_id
            WHERE e.chat_id=? AND e.event_at>=? AND e.event_at<?
              AND e.user_id<>''
            GROUP BY e.user_id
            ORDER BY messages DESC, e.user_id ASC
            LIMIT ?
        """, (str(chat_id), start_utc.isoformat(), end_utc.isoformat(), max(1, min(10, int(limit))))).fetchall()
    return [
        {
            "user_id": str(row["user_id"]),
            "name": str(row["display_name"] or "عضو")[:28],
            "username": str(row["username"] or ""),
            "messages": int(row["messages"] or 0),
        }
        for row in rows
    ]


def _shape(text):
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(str(text)), base_dir="R")
    except Exception as exc:
        raise RuntimeError("Persian report rendering requires arabic-reshaper and python-bidi") from exc


def _font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf" if bold else "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _dashboard_data(chat_id, start_utc, end_utc, previous_start_utc=None):
    """Collect only metrics that are actually persisted for this group."""
    _ensure()
    start, end = start_utc.isoformat(), end_utc.isoformat()
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mg_moderation_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            user_id TEXT NOT NULL, rule TEXT NOT NULL,
            removed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
        )""")
        member_rows = db.execute(
            """SELECT user_id,first_name,username,joined_at,last_seen,message_count
               FROM mg_group_members WHERE chat_id=?""", (str(chat_id),)
        ).fetchall()
        moderation = db.execute(
            """SELECT rule,COUNT(*) AS total,COALESCE(SUM(removed),0) AS removed
               FROM mg_moderation_events WHERE chat_id=? AND datetime(created_at)>=datetime(?)
                 AND datetime(created_at)<datetime(?) GROUP BY rule""",
            (str(chat_id), start, end),
        ).fetchall()
        previous = db.execute(
            """SELECT COUNT(*) AS n FROM mg_group_message_events
               WHERE chat_id=? AND event_at>=? AND event_at<?""",
            (str(chat_id), previous_start_utc.isoformat() if previous_start_utc else start, start),
        ).fetchone()
        current = db.execute(
            """SELECT COUNT(*) AS n,COUNT(DISTINCT user_id) AS active
               FROM mg_group_message_events WHERE chat_id=? AND event_at>=? AND event_at<?""",
            (str(chat_id), start, end),
        ).fetchone()
    members = list(member_rows)
    known_total = len(members)
    new_members = 0
    active30 = 0
    for row in members:
        try:
            if row["joined_at"] and datetime.fromisoformat(row["joined_at"]) >= start_utc:
                new_members += 1
        except (TypeError, ValueError):
            pass
        try:
            if row["last_seen"] and datetime.fromisoformat(row["last_seen"]) >= end_utc - timedelta(days=30):
                active30 += 1
        except (TypeError, ValueError):
            pass
    moderation_map = {str(r["rule"]): (int(r["total"] or 0), int(r["removed"] or 0)) for r in moderation}
    deleted = sum(v[1] for v in moderation_map.values())
    warnings = 0
    try:
        with connect() as db:
            warnings = int(db.execute(
                """SELECT COUNT(*) FROM mg_moderation_warnings
                   WHERE chat_id=? AND datetime(created_at)>=datetime(?)
                     AND datetime(created_at)<datetime(?)""", (str(chat_id), start, end)
            ).fetchone()[0] or 0)
    except Exception:
        warnings = 0
    top = _top_chatters(chat_id, start_utc, end_utc, limit=3)
    messages = int(current["n"] or 0)
    active = int(current["active"] or 0)
    previous_messages = int(previous["n"] or 0)
    delta = messages - previous_messages
    pct = (delta * 100.0 / previous_messages) if previous_messages else None
    hourly = [0] * 24
    with connect() as db:
        rows = db.execute(
            "SELECT event_at FROM mg_group_message_events WHERE chat_id=? AND event_at>=? AND event_at<?",
            (str(chat_id), start, end),
        ).fetchall()
    for row in rows:
        try:
            hourly[datetime.fromisoformat(row["event_at"]).astimezone(TIMEZONE).hour] += 1
        except Exception:
            pass
    return {
        "known_total": known_total, "new_members": new_members, "active30": active30,
        "messages": messages, "active": active, "previous_messages": previous_messages,
        "message_delta": delta, "message_pct": pct, "hourly": hourly, "top": top,
        "deleted": deleted, "warnings": warnings,
        "blocked": moderation_map.get("ban", (0, 0))[0],
        "muted": moderation_map.get("mute", (0, 0))[0],
        "links": moderation_map.get("link", (0, 0))[1],
        "moderation": moderation_map,
        "settings": get_group_settings(chat_id) or {},
    }


def create_daily_report_card(title, report_date, messages, active_users, hourly, top_chatters=None, dashboard=None):
    """Render the full 1024x1536 reference-style group report, with per-group live values."""
    dashboard = dashboard or {}
    top_chatters = list(top_chatters or dashboard.get("top") or [])[:3]
    width, height = 1024, 1536
    bg, panel, border = "#030916", "#071321", "#26364d"
    white, muted, blue, cyan = "#eef4ff", "#9aaac0", "#72aaff", "#37d6df"
    green, red, orange, purple = "#58d77d", "#f06b77", "#ffb34e", "#a68cff"
    image = Image.new("RGB", (width, height), bg)
    d = ImageDraw.Draw(image)

    def rect(box, fill=panel, outline=border, radius=12, w=1):
        d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=w)

    def txt(x, y, value, size=16, color=white, bold=False, anchor="mm"):
        value = str(value)
        d.text((x, y), _shape(value), font=_font(size, bold), fill=color, anchor=anchor)

    def line(points, fill=border, w=1):
        d.line(points, fill=fill, width=w)

    def fit(value, limit=23):
        value = str(value or "")
        return value if len(value) <= limit else value[:limit-1] + "…"

    def fa_num(value):
        return str(value).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))

    def panel_title(box, title, icon=""):
        x1,y1,x2,_=box
        txt((x1+x2)//2,y1+27,(icon+"  "+title).strip(),18,blue,True)
        line((x1+12,y1+51,x2-12,y1+51),border,1)

    # Header: date block, central identity and brand block.
    rect((16,16,258,132), "#060f1e", "#26364d", 14)
    txt(137,43,"تاریخ گزارش",16,white,True)
    try:
        import jdatetime
        gregorian_date=datetime.strptime(str(report_date),"%Y/%m/%d").date()
        jalali_date=jdatetime.date.fromgregorian(date=gregorian_date)
        shown_date=f"{jalali_date.day} {jalali_date.strftime('%B')} {jalali_date.year}"
    except Exception:
        shown_date=str(report_date)
    txt(137,72,shown_date,15,white)
    txt(137,101,"ساعت: ۰۰:۰۰:۰۰",13,muted)
    d.ellipse((33,47,83,97),outline="#39cce6",width=3)
    d.line((58,53,58,72,70,80),fill="#39cce6",width=3)
    rect((790,16,1008,132), "#060f1e", "#26364d", 14)
    txt(899,48,"MASIH",20,blue,True)
    txt(899,76,"GUARD BALE",17,blue,True)
    txt(899,105,"نسخه پیشرفته  •  آنلاین",12,green)
    d.polygon([(817,42),(846,33),(874,42),(870,83),(845,103),(821,83)],outline="#278ee8",fill="#07182a")
    d.line([(830,52),(844,44),(859,52),(856,78),(844,90),(833,78),(830,52)],fill="#278ee8",width=2)
    txt(524,42,"گزارش آماری روزانه گروه",29,white,True)
    txt(524,82,"MASIH HACKERING",28,blue,True)
    txt(524,113,"گزارش خودکار ربات MASIH GUARD BALE",14,muted)

    # Greeting and group health.
    rect((16,148,1008,254), "#071b25", "#26364d", 14)
    rect((17,149,23,253), green, green, 3)
    txt(290,183,"سلام مدیران گروه!",20,white,True)
    txt(290,218,"گزارش فعالیت ثبت‌شده گروه آماده است.",15,muted)
    # Bot portrait mark, drawn as vector so it remains crisp at 1024px.
    d.ellipse((315,163,387,239),fill="#dce8f2",outline="#7892aa",width=2)
    d.rounded_rectangle((327,181,375,218),radius=13,fill="#0b1727",outline="#53c9e8",width=2)
    d.ellipse((339,193,347,201),fill="#36d6ee")
    d.ellipse((355,193,363,201),fill="#36d6ee")
    d.rounded_rectangle((337,218,365,232),radius=7,fill="#e8f1f8")
    txt(785,179,"وضعیت کلی گروه",15,white)
    growth = "رشد عالی" if messages > int(dashboard.get("previous_messages",0)) else ("فعالیت ثابت" if messages == int(dashboard.get("previous_messages",0)) else "کاهش فعالیت")
    txt(785,215,growth,25,green if growth in ("رشد عالی","فعالیت ثابت") else red,True)
    txt(955,215,"●",24,green)

    # Six KPI cards, right-to-left like the reference.
    kpis = [
        ("کاربران فعال", f"{active_users:,}", "در ۲۴ ساعت اخیر", cyan),
        ("پیام‌های ارسال‌شده", f"{messages:,}", f"{int(dashboard.get('message_delta',0)):+,} نسبت به قبل", orange),
        ("رشد خالص پیام‌ها", f"{int(dashboard.get('message_delta',0)):+,}", (f"{dashboard['message_pct']:+.1f}٪ نسبت به قبل" if dashboard.get("message_pct") is not None else "بدون داده مقایسه"), blue),
        ("اعضای خروجی", "ثبت نشده", "داده خروج اعضا موجود نیست", red),
        ("اعضای جدید", f"{int(dashboard.get('new_members',0)):,}", "ورودهای ثبت‌شده توسط ربات", green),
        ("اعضای ثبت‌شده", f"{int(dashboard.get('known_total',0)):,}", "اعضای مشاهده‌شده توسط ربات", purple),
    ]
    x_positions=[891,724,557,390,223,56]
    for x,(label,value,sub,color) in zip(x_positions,kpis):
        rect((x-78,268,x+78,438), "#071321", "#2a3a50", 11)
        # Compact line-art symbols echo the six colored reference icons.
        if x == 891:
            d.ellipse((x-61,285,x-39,307),outline=color,width=3)
            d.arc((x-66,299,x-34,326),180,360,fill=color,width=3)
        elif x == 724:
            d.ellipse((x-62,284,x-42,304),fill=color)
            d.ellipse((x-42,300,x-22,320),outline=color,width=3)
            d.line((x-48,310,x-31,310),fill=color,width=3)
        elif x == 557:
            d.ellipse((x-61,285,x-41,305),fill=color)
            d.line((x-51,307,x-51,323),fill=color,width=3)
            d.line((x-62,315,x-40,315),fill=color,width=3)
        elif x == 390:
            d.line((x-65,316,x-52,301,x-42,308,x-24,286),fill=color,width=3)
            d.polygon([(x-24,286),(x-34,288),(x-26,297)],fill=color)
        elif x == 223:
            d.rounded_rectangle((x-65,286,x-34,310),radius=5,outline=color,width=3)
            d.line((x-58,295,x-41,295),fill=color,width=2)
        else:
            d.ellipse((x-62,286,x-40,308),outline=color,width=3)
            d.arc((x-68,300,x-34,329),180,360,fill=color,width=3)
        txt(x+17,297,label,14,color,True)
        txt(x,350,value,22,white,True)
        txt(x,399,fit(sub,19),11,green if color in (green,cyan) else muted)

    # Two charts.
    left=(16,452,507,718); right=(520,452,1008,718)
    rect(left); rect(right)
    panel_title(left,"نمودار فعالیت ۲۴ ساعته","")
    panel_title(right,"منابع ورود اعضا","")
    # Hourly line chart with local-time buckets.
    lx1,ly1,lx2,ly2=58,526,485,675
    for tick in range(5):
        y=ly2-int((ly2-ly1)*tick/4)
        line((lx1,y,lx2,y),"#1c2b40",1)
        txt(lx1-9,y,str(int(max(hourly or [0])*tick/4)),10,muted,"", "rm")
    vals=list(hourly or [0]*24)
    vmax=max(vals) if max(vals)>0 else 1
    pts=[]
    for i,v in enumerate(vals[:24]):
        x=lx1+int((lx2-lx1)*i/23)
        y=ly2-int((ly2-ly1-8)*v/vmax)
        pts.append((x,y))
    if len(pts)>1:
        line(pts,blue,3)
        for x,y in pts:
            d.ellipse((x-4,y-4,x+4,y+4),fill=blue)
    for h in range(0,24,3):
        x=lx1+int((lx2-lx1)*h/23)
        txt(x,696,f"{h:02d}:00",10,muted)
    # Keep the reference doughnut layout; do not invent source percentages.
    cx,cy=625,590
    d.ellipse((cx-72,cy-72,cx+72,cy+72),outline="#34465f",width=22)
    txt(cx,cy-5,"کل ورود",15,white,True)
    txt(cx,cy+20,str(int(dashboard.get("new_members",0))),18,white,True)
    for i,label in enumerate(("دعوت کاربران","لینک گروه","جستجو در تلگرام","سایر گروه‌ها","سایر")):
        y=530+i*34
        d.ellipse((750,y-5,762,y+7),fill=(blue,green,orange,purple,muted)[i])
        txt(775,y,label,13,white,False,"lm")
        txt(982,y,"ثبت نشده",10,muted,False,"rm")

    # Three middle panels.
    boxes=[(16,732,353,1046),(366,732,657,1046),(670,732,1008,1046)]
    for b in boxes: rect(b)
    panel_title(boxes[0],"مقایسه با بازه قبل")
    panel_title(boxes[1],"آمار مدیریت و نظارت")
    panel_title(boxes[2],"سه کاربر برتر از نظر فعالیت","🏆")
    comparisons=[
        ("اعضای ثبت‌شده",f"{int(dashboard.get('known_total',0)):,}","تعداد مشاهده‌شده"),
        ("اعضای جدید",f"{int(dashboard.get('new_members',0)):,}","ورود ثبت‌شده"),
        ("اعضای خروجی","ثبت نشده","رویداد خروج ذخیره نمی‌شود"),
        ("پیام‌های ارسال‌شده",f"{messages:,}",f"{int(dashboard.get('message_delta',0)):+,} نسبت به قبل"),
        ("کاربران فعال",f"{active_users:,}","در ۲۴ ساعت"),
    ]
    for i,(label,value,delta) in enumerate(comparisons):
        y=790+i*48
        txt(42,y,label,12,white,False,"lm")
        txt(236,y,value,13,white,True,"rm")
        txt(336,y,fit(delta,15),9,green if delta.startswith("+") else muted,False,"rm")
        line((29,y+23,340,y+23),"#1a293c",1)
    mods=[
        ("پیام‌های حذف‌شده",dashboard.get("deleted",0),"🗑"),
        ("کاربران اخطار داده‌شده",dashboard.get("warnings",0),"⚠"),
        ("کاربران مسدودشده",dashboard.get("blocked",0),"⛔"),
        ("کاربران muted شده",dashboard.get("muted",0),"🔕"),
        ("لینک‌های حذف‌شده",dashboard.get("links",0),"🔗"),
    ]
    for i,(label,value,icon) in enumerate(mods):
        y=790+i*48
        txt(394,y,icon,16,orange)
        txt(422,y,label,12,white,False,"lm")
        txt(638,y,f"{int(value):,}",13,white,True,"rm")
        line((380,y+23,644,y+23),"#1a293c",1)
    if top_chatters:
        for i,item in enumerate(top_chatters):
            y=817+i*67
            rect((682,y-25,996,y+28),"#0a1a2a","#24364b",8)
            medal_colors=("#e6b83f","#b9c5d1","#c58a59")
            d.ellipse((688,y-15,713,y+15),fill=medal_colors[i],outline="#f1d78b",width=1)
            txt(700,y,str(i+1),14,"#172131",True)
            # Circular neutral avatar placeholder; never reuse another group's profile.
            d.ellipse((724,y-20,764,y+20),fill="#10263a",outline="#42607b",width=2)
            d.ellipse((738,y-14,750,y-2),fill="#7ea0bc")
            d.rounded_rectangle((732,y+1,756,y+16),radius=7,fill="#29435e")
            username=str(item.get("username") or "").strip()
            who=("@" + username) if username else fit(item.get("name") or "عضو",18)
            txt(777,y,fit(who,18),13,blue,True,"lm")
            txt(978,y,f"{int(item.get('messages') or 0):,}",13,white,True,"rm")
    else:
        txt(835,885,"هنوز فعالیتی ثبت نشده است",13,muted)

    # Bottom panels: topic counts, peak hours, and real group settings.
    bottom=[(16,1060,353,1298),(366,1060,657,1298),(670,1060,1008,1298)]
    for b in bottom: rect(b)
    panel_title(bottom[0],"محبوب‌ترین موضوعات امروز","🔥")
    txt(184,1147,"موضوعات پیام‌ها ذخیره نمی‌شوند",13,muted)
    txt(184,1181,"برای حفظ حریم خصوصی",12,muted)
    txt(184,1213,"دادهٔ ساختگی نمایش داده نمی‌شود",11,muted)
    panel_title(bottom[1],"ساعات اوج فعالیت","👑")
    ranked=sorted(enumerate(vals[:24]),key=lambda item:item[1],reverse=True)[:5]
    for i,(hour,count) in enumerate(ranked):
        y=1122+i*34
        txt(390,y,f"{hour:02d}:00 - {((hour+1)%24):02d}:00",12,white,False,"lm")
        txt(635,y,f"{count:,}",12,blue,True,"rm")
        line((382,y+15,642,y+15),"#1a293c",1)
    panel_title(bottom[2],"وضعیت گروه","🛡")
    settings=dashboard.get("settings") if isinstance(dashboard.get("settings"),dict) else {}
    moderation_filters=settings.get("moderation_filters",{})
    if not isinstance(moderation_filters,dict):
        moderation_filters={}
    active_filters=sum(1 for value in moderation_filters.values() if value)
    status=[
        ("ربات","فعال"),
        ("فیلترهای فعال",str(active_filters) + " مورد" if active_filters else "خاموش"),
        ("ضدفلود","فعال" if settings.get("moderation_flood_enabled") else "نامشخص"),
        ("ضدتبلیغ","فعال" if settings.get("moderation_ad_filter") else "نامشخص"),
        ("حالت گروه","اطلاعات در دسترس نیست"),
    ]
    for i,(label,value) in enumerate(status):
        y=1122+i*34
        txt(697,y,label,13,white,False,"lm")
        txt(987,y,fit(value,18),11,green if value=="فعال" else muted,False,"rm")
        line((684,y+15,994,y+15),"#1a293c",1)

    # Congratulatory footer, preserving the reference composition.
    rect((16,1314,1008,1450),"#071321","#29415e",14)
    txt(512,1356,"تبریک! گزارش امروز گروه شما آماده شد",25,"#f3c86b",True)
    txt(512,1400,"با ادامهٔ فعالیت اعضا، گزارش‌های دقیق‌تری ثبت خواهد شد.",16,white)
    # Small celebratory vector accents matching the reference's footer balance.
    d.polygon([(72,1360),(95,1328),(118,1360),(105,1393)],fill="#e7a52f")
    d.polygon([(900,1380),(934,1350),(969,1357),(942,1393)],fill="#58d77d")
    txt(512,1480,"گزارش خودکار ربات MASIH GUARD BALE  •  『 Masih Hackring 』",14,muted)
    txt(512,1507,"گزارش بر پایه داده‌های واقعی ثبت‌شده توسط ربات است.",11,muted)
    handle,path=tempfile.mkstemp(prefix="mg-group-dashboard-",suffix=".png")
    os.close(handle)
    image.save(path,"PNG",optimize=True)
    return path


def send_group_stats_report(bot, chat_id):
    """Send the same full report layout for every group, populated only from that group's data."""
    _ensure()
    end_local=datetime.now(TIMEZONE)
    start_local=end_local-timedelta(hours=24)
    start_utc=start_local.astimezone(timezone.utc)
    end_utc=end_local.astimezone(timezone.utc)
    data=_dashboard_data(chat_id,start_utc,end_utc,start_utc-timedelta(hours=24))
    title=_group_title(chat_id)
    path=create_daily_report_card(
        title,start_local.strftime("%Y/%m/%d"),data["messages"],data["active"],
        data["hourly"],data["top"],data,
    )
    try:
        bot.send_photo(chat_id,path,caption=(
            f"📊 <b>گزارش آماری گروه {html.escape(title)}</b>\n"
            f"بازه: {start_local:%Y/%m/%d %H:%M} تا {end_local:%Y/%m/%d %H:%M}\n"
            f"پیام‌های ثبت‌شده: <b>{data['messages']:,}</b> | کاربران فعال: <b>{data['active']:,}</b>\n"
            "این گزارش فقط از داده‌های واقعی همین گروه ساخته شده؛ بخش‌هایی که ربات ثبت نمی‌کند با «ثبت نشده» مشخص شده‌اند.",
        ),parse_mode="HTML")
        return True
    finally:
        try: os.remove(path)
        except OSError: pass

def send_daily_group_report(bot, chat_id, report_date=None, mark_sent=True):
    if not group_vip_active(chat_id):
        return False
    _ensure()
    local_now = datetime.now(TIMEZONE)
    end_local = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    if report_date is None:
        report_date = end_local.date().isoformat()
    start_local = end_local - timedelta(days=1)
    start_utc = start_local.astimezone(timezone.utc)
    end_utc = end_local.astimezone(timezone.utc)
    dashboard = _dashboard_data(chat_id, start_utc, end_utc, start_utc-timedelta(days=1))
    messages, active_users, hourly = dashboard["messages"], dashboard["active"], dashboard["hourly"]
    top_chatters = dashboard["top"]
    title = _group_title(chat_id)
    path = create_daily_report_card(title, start_local.strftime("%Y/%m/%d"), messages, active_users, hourly, top_chatters, dashboard)
    try:
        bot.send_photo(
            chat_id,
            path,
            caption=(
                f"📊 <b>گزارش روزانهٔ فعالیت گروه {html.escape(title)}</b>\n"
                f"بازهٔ زمانی: {start_local:%Y/%m/%d %H:%M} تا {end_local:%Y/%m/%d %H:%M} (به وقت تهران)\n"
                f"💬 تعداد پیام‌های ثبت‌شده: <b>{messages:,}</b> | 👥 تعداد اعضای فعال: <b>{active_users:,}</b>\n"
                + ("🏆 سه عضو پُرفعال: " + "، ".join(f"{html.escape(item['name'])} ({item['messages']:,})" for item in top_chatters) + "\n" if top_chatters else "🏆 در این بازه عضو فعالی ثبت نشده است.\n")
                + "این گزارش فقط بر پایهٔ پیام‌هایی است که ربات دریافت و ثبت کرده است."
            ),
            parse_mode="HTML",
        )
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if mark_sent:
        with connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO mg_daily_group_reports(chat_id,report_date,sent_at) VALUES(?,?,?)",
                (str(chat_id), report_date, datetime.now(timezone.utc).isoformat()),
            )
    return True


def run_daily_reports(bot):
    """Send at most one report per active VIP group and Tehran calendar day."""
    _ensure()
    local_now = datetime.now(TIMEZONE)
    report_date = local_now.date().isoformat()
    with connect() as db:
        groups = db.execute("SELECT chat_id FROM groups WHERE access_until IS NOT NULL AND access_until<>''").fetchall()
    for row in groups:
        chat_id = str(row["chat_id"])
        with connect() as db:
            sent = db.execute(
                "SELECT 1 FROM mg_daily_group_reports WHERE chat_id=? AND report_date=?",
                (chat_id, report_date),
            ).fetchone()
        if sent or not group_vip_active(chat_id):
            continue
        try:
            send_daily_group_report(bot, chat_id, report_date)
        except Exception:
            log.exception("Daily analytics report failed for group %s", chat_id)


def handle_vip_analytics_command(bot, message):
    """Provide observed weekly/monthly group activity summaries to VIP admins."""
    chat = message.get("chat") or {}
    if chat.get("type") not in GROUP_TYPES:
        return False
    command = " ".join(str(message.get("text") or "").strip().split())
    periods = {
        "گزارش هفتگی گروه": 7,
        "گزارش ماهانه گروه": 30,
        "رتبه‌بندی اعضا": 1,
    }
    if command not in periods:
        return False
    sender = message.get("from") or message.get("from_user") or {}
    uid, chat_id = sender.get("id"), chat.get("id")
    if uid is None or chat_id is None:
        return True
    try:
        from moderation_service import is_group_admin
        if is_group_admin(bot, chat_id, uid) is not True:
            bot.send_message(chat_id, "⛔ گزارش تحلیلی فقط برای مدیر تأییدشده همین گروه در دسترس است.")
            return True
        if not group_vip_active(chat_id):
            bot.send_message(chat_id, "👑 گزارش تحلیلی پیشرفته مخصوص اشتراک فعال VIP است.")
            return True
        _ensure()
        days = periods[command]
        end_local = datetime.now(TIMEZONE)
        start_local = end_local - timedelta(days=days)
        start_utc = start_local.astimezone(timezone.utc)
        end_utc = end_local.astimezone(timezone.utc)
        messages, active_users, _hourly = _report_metrics(chat_id, start_utc, end_utc)
        top = _top_chatters(chat_id, start_utc, end_utc, limit=10)
        title = html.escape(str(chat.get("title") or chat_id)[:100])
        period_title = "امروز" if days == 1 else "۷ روز گذشته" if days == 7 else "۳۰ روز گذشته"
        lines = [
            "『 <b>MASIH GUARD · گزارش VIP</b> 』",
            f"🏷️ <b>گروه:</b> {title}",
            f"🗓️ <b>بازه:</b> {period_title}",
            f"💬 <b>پیام‌های ثبت‌شده:</b> {messages:,}",
            f"👥 <b>اعضای فعال:</b> {active_users:,}",
            "",
            "<b>🏆 رتبه‌بندی اعضا</b>",
        ]
        if top:
            for index, item in enumerate(top, 1):
                name = html.escape(str(item.get("name") or "عضو")[:40])
                lines.append(f"{index}. {name} — <b>{int(item.get('messages') or 0):,}</b> پیام")
        else:
            lines.append("در این بازه فعالیتی ثبت نشده است.")
        lines.extend(["", "<i>آمار فقط از پیام‌هایی محاسبه شده که ربات دریافت کرده است؛ داده‌های پیش از نصب یا زمان قطعی ربات در آن نیست.</i>"])
        bot.send_message(chat_id, "\n".join(lines), parse_mode="HTML")
    except Exception:
        log.exception("VIP analytics command failed for group %s", chat_id)
        bot.send_message(chat_id, "⚠️ گزارش تحلیلی آماده نشد؛ جزئیات خطا در لاگ سرور ثبت شد.")
    return True
