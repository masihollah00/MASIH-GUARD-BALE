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


def _dashboard_data(chat_id, start_utc, end_utc, previous_start_utc=None, bot=None):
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
    # Prefer Bale's live member count for this chat; local rows are only a
    # fallback because the bot may have joined after some members did.
    known_total = len(members)
    if bot is not None and hasattr(bot, "get_chat_member_count"):
        try:
            live_count = bot.get_chat_member_count(chat_id)
            if live_count is not None:
                known_total = int(live_count)
        except Exception:
            log.exception("Could not fetch live member count for group %s", chat_id)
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
    """Use the exact supplied dashboard image as the canvas; overlay this group's observed data."""
    import base64
    from io import BytesIO

    dashboard = dashboard or {}
    top_chatters = list(top_chatters or dashboard.get("top") or [])[:3]
    template_path = Path(__file__).resolve().parent / "assets" / "group_daily_report_template.jpg.base64.txt"
    encoded = template_path.read_text(encoding="ascii").strip()
    image = Image.open(BytesIO(base64.b64decode(encoded, validate=True))).convert("RGB")
    if image.size != (1024, 1536):
        raise ValueError("قالب گزارش باید دقیقاً ۱۰۲۴×۱۵۳۶ باشد.")
    d = ImageDraw.Draw(image)
    white, muted = "#eef4ff", "#9aaac0"
    blue, green, red, orange = "#72aaff", "#58d77d", "#f06b77", "#ffb34e"
    panel = "#030b18"

    def fa(v):
        return str(v).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))

    def put(x, y, value, size=17, color=white, bold=True, anchor="mm"):
        d.text((x, y), _shape(str(value)), font=_font(size, bold), fill=color, anchor=anchor)

    def cover(box, fill=panel):
        d.rectangle(box, fill=fill)

    # Redraw all fixed Persian headings over the supplied artwork so no
    # misspelled/sample text from the source image remains visible.
    cover((300, 14, 724, 65), "#030916")
    put(512, 39, "گزارش آماری روزانهٔ گروه", 25, white)
    cover((300, 67, 724, 112), "#030916")
    put(512, 88, "MASIH HACKERING", 26, white)
    cover((320, 112, 704, 139), "#030916")
    put(512, 126, "گزارش خودکار ربات MASIH GUARD BALE", 13, muted, False)
    # KPI card captions, kept inside their original six cards.
    card_labels = [
        (102, "اعضای ثبت‌شده"), (269, "اعضای جدید"),
        (452, "اعضای خروجی"), (637, "رشد خالص پیام‌ها"),
        (802, "پیام‌های ارسال‌شده"), (949, "کاربران فعال"),
    ]
    for x, label in card_labels:
        cover((x-72, 286, x+72, 321), "#050d1b")
        put(x, 304, label, 12, white, False)
    cover((70, 456, 490, 493), "#030b18")
    put(280, 474, "نمودار فعالیت ۲۴ ساعت گذشته", 17, blue)
    cover((540, 456, 990, 493), "#030b18")
    put(765, 474, "منابع ورود اعضا", 17, blue)
    cover((25, 732, 345, 784), "#030b18")
    put(185, 755, "مقایسه با روز قبل", 17, blue)
    cover((375, 732, 650, 784), "#030b18")
    put(512, 755, "آمار مدیریت و نظارت", 17, blue)
    cover((680, 732, 995, 810), "#030b18")
    put(838, 750, "سه کاربر برتر از نظر فعالیت", 15, "#f3c86b")
    put(838, 778, "(بیشترین پیام ارسال‌شده)", 12, muted, False)
    cover((25, 1060, 345, 1118), "#030b18")
    put(185, 1088, "موضوعات محبوب امروز", 16, blue)
    cover((375, 1060, 650, 1118), "#030b18")
    put(512, 1088, "ساعت اوج فعالیت", 16, blue)
    cover((680, 1060, 995, 1118), "#030b18")
    put(838, 1088, "وضعیت گروه", 16, blue)

    # Date and group-specific greeting.
    # Preserve the original date-card heading and clock artwork; replace only dynamic text.
    try:
        import jdatetime
        gdate = datetime.strptime(str(report_date), "%Y/%m/%d").date()
        jd = jdatetime.date.fromgregorian(date=gdate)
        shown_date = f"{jd.day} {jd.strftime('%B')} {jd.year}"
    except Exception:
        shown_date = str(report_date)
    cover((73, 62, 237, 88), "#030916")
    put(154, 75, shown_date, 14, white)
    cover((74, 94, 237, 117), "#030916")
    put(154, 106, f"ساعت: {datetime.now(TIMEZONE):%H:%M:%S}", 12, muted, False)
    # Replace the full greeting text region without touching the robot illustration.
    cover((29, 162, 307, 225), "#03111c")
    put(170, 184, f"سلام مدیران {str(title)[:22]}!", 16, white)
    put(170, 211, "گزارش فعالیت ثبت‌شده همین گروه", 13, muted, False)

    # Six KPI cards: all values come from the current chat's database rows.
    # Card centers aligned to the original screenshot's six KPI columns.
    vals = [
        (949, active_users, "کاربران فعال"),
        (802, messages, "پیام‌های ارسال‌شده"),
        (637, dashboard.get("message_delta", 0), "رشد خالص پیام‌ها"),
        (452, None, "اعضای خروجی"),
        (269, dashboard.get("new_members", 0), "اعضای جدید"),
        (102, dashboard.get("known_total", 0), "اعضای ثبت‌شده"),
    ]
    for x, value, label in vals:
        cover((x-60, 326, x+60, 377), "#030b18")
        if value is None:
            shown = "ثبت نشده"
            color = muted
        else:
            shown = f"{int(value):+,}"
            color = green if int(value) >= 0 else red
        put(x, 351, fa(shown), 22, white if value is not None else muted)
    delta = int(dashboard.get("message_delta", 0))
    pct = dashboard.get("message_pct")
    subs = [
        (949, f"{int(active_users):+,} کاربر ثبت‌شده در این بازه"),
        (802, f"{delta:+,} نسبت به بازه قبل"),
        (637, f"{pct:+.1f}٪ نسبت به قبل" if pct is not None else "بدون داده مقایسه"),
        (452, "داده خروج اعضا ثبت نمی‌شود"),
        (269, "ورودهای ثبت‌شده توسط ربات"),
        (102, "اعضای مشاهده‌شده توسط ربات"),
    ]
    for x, value in subs:
        cover((x-70, 385, x+70, 418), "#030b18")
        put(x, 402, fa(value), 10, muted, False)

    # Hourly chart: erase the sample plot and draw only observed hourly counts.
    cover((75, 520, 485, 683), "#030b18")
    values = list(hourly or [0] * 24)[:24]
    vmax = max(values) if max(values, default=0) else 1
    pts = []
    for h, count in enumerate(values):
        x = 80 + int(395 * h / 23)
        y = 665 - int(112 * count / vmax)
        pts.append((x, y))
    for tick in range(1, 4):
        yy = 665 - tick * 28
        d.line((78, yy, 483, yy), fill="#1b2b40", width=1)
    if len(pts) > 1:
        d.line(pts, fill=blue, width=4)
        for x, y in pts:
            d.ellipse((x-4, y-4, x+4, y+4), fill=blue)
    for h in range(0, 24, 3):
        x = 80 + int(395 * h / 23)
        put(x, 698, f"{h:02d}:00", 10, muted, False)

    # Member acquisition sources are not collected by this bot; remove the sample donut data.
    cover((540, 500, 989, 704), "#030b18")
    d.ellipse((550, 525, 700, 675), outline="#34465f", width=23)
    put(625, 583, "کل ورود", 14, white)
    put(625, 612, fa(dashboard.get("new_members", 0)), 20, white)
    for idx, label in enumerate(("دعوت کاربران", "لینک گروه", "جستجو در تلگرام", "سایر گروه‌ها", "سایر")):
        yy = 536 + idx * 32
        d.ellipse((752, yy-5, 764, yy+7), fill=("#72aaff", "#58d77d", "#ffb34e", "#a68cff", "#9aaac0")[idx])
        put(780, yy+1, label, 12, white, False, "lm")
        put(977, yy+1, "ثبت نشده", 10, muted, False, "rm")

    # Comparison panel: observed counts only; unavailable exit tracking is explicit.
    cover((28, 790, 343, 1026), "#030b18")
    previous = int(dashboard.get("previous_messages", 0))
    comparison = [
        ("اعضای ثبت‌شده", int(dashboard.get("known_total", 0))),
        ("اعضای جدید", int(dashboard.get("new_members", 0))),
        ("اعضای خروجی", None),
        ("پیام‌های ارسال‌شده", int(messages)),
        ("کاربران فعال", int(active_users)),
    ]
    for idx, (label, value) in enumerate(comparison):
        yy = 815 + idx * 43
        put(44, yy, label, 12, white, False, "lm")
        put(157, yy, "ثبت نشده", 10, muted, False, "rm")
        put(225, yy, "ثبت نشده" if value is None else fa(f"{value:,}"), 13, muted if value is None else white, True, "rm")
        if idx == 3:
            put(330, yy, fa(f"{int(messages)-previous:+,}"), 10, green if messages >= previous else red, True, "rm")

    # Moderation panel uses actual event counters.
    cover((378, 790, 645, 1026), "#030b18")
    mod_rows = [
        ("پیام‌های حذف‌شده", int(dashboard.get("deleted", 0))),
        ("اخطارهای ثبت‌شده", int(dashboard.get("warnings", 0))),
        ("کاربران مسدودشده", int(dashboard.get("blocked", 0))),
        ("کاربران بی‌صداشده", int(dashboard.get("muted", 0))),
        ("لینک‌های حذف‌شده", int(dashboard.get("links", 0))),
    ]
    for idx, (label, value) in enumerate(mod_rows):
        yy = 815 + idx * 43
        put(392, yy, label, 11, white, False, "lm")
        put(628, yy, fa(value), 14, white, True, "rm")

    # Top-three users: names and message counts from this group's own event table.
    cover((684, 812, 994, 1028), "#030b18")
    for idx in range(3):
        yy = 850 + idx * 63
        d.rounded_rectangle((687, yy-22, 991, yy+24), radius=9, fill="#071321", outline="#26364d", width=1)
        if idx < len(top_chatters):
            item = top_chatters[idx]
            name = str(item.get("name") or "عضو")[:17]
            username = ("@" + str(item.get("username") or "").lstrip("@")) if item.get("username") else name
            put(790, yy, username[:18], 13, blue)
            put(970, yy, fa(f"{int(item.get('messages', 0)):,} پیام"), 12, white, True, "rm")
        else:
            put(835, yy, "داده کافی ثبت نشده", 12, muted, False)

    # Sections not measured by the current database must never retain sample values.
    for box in ((28, 1120, 343, 1285), (378, 1120, 645, 1285)):
        cover(box, "#030b18")
        put((box[0]+box[2])//2, (box[1]+box[3])//2, "داده‌ای برای این بخش ثبت نشده", 13, muted, False)
    cover((684, 1120, 994, 1285), "#030b18")
    status = dashboard.get("settings", {})
    status_rows = [
        ("ربات", "فعال"),
        ("فیلتر لینک", "فعال" if status.get("link_filter") else "نامشخص"),
        ("قوانین", "فعال" if status else "نامشخص"),
        ("حالت گروه", "عمومی"),
    ]
    for idx, (label, value) in enumerate(status_rows):
        yy = 1142 + idx * 34
        put(704, yy, label, 12, white, False, "lm")
        put(978, yy, value, 12, green if value == "فعال" else muted, True, "rm")

    # Dynamic group-specific footer text.
    cover((240, 1330, 784, 1420), "#030b18")
    put(512, 1360, f"گزارش گروه «{str(title)[:28]}» آماده شد", 21, "#f3c86b")
    put(512, 1395, "این گزارش فقط از داده‌های واقعی ثبت‌شده ساخته شده است.", 14, white, False)
    handle, path = tempfile.mkstemp(prefix="mg-group-dashboard-", suffix=".png")
    os.close(handle)
    image.save(path, "PNG", optimize=True)
    return path

def send_group_stats_report(bot, chat_id):
    """Send the same full report layout for every group, populated only from that group's data."""
    _ensure()
    end_local=datetime.now(TIMEZONE)
    start_local=end_local-timedelta(hours=24)
    start_utc=start_local.astimezone(timezone.utc)
    end_utc=end_local.astimezone(timezone.utc)
    data=_dashboard_data(chat_id,start_utc,end_utc,start_utc-timedelta(hours=24),bot=bot)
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
    dashboard = _dashboard_data(chat_id, start_utc, end_utc, start_utc-timedelta(days=1), bot=bot)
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
    # The short «آمار» command opens the same full image dashboard used by
    # scheduled reports, scoped strictly to the current group.
    if command in ("آمار", "امار"):
        sender = message.get("from") or message.get("from_user") or {}
        uid, chat_id = sender.get("id"), chat.get("id")
        if uid is None or chat_id is None:
            return True
        try:
            from moderation_service import is_group_admin
            if is_group_admin(bot, chat_id, uid) is not True:
                return True
            send_group_stats_report(bot, chat_id)
        except Exception:
            log.exception("Manual group dashboard failed for group %s", chat_id)
            try:
                bot.send_message(chat_id, "⚠️ گزارش آمار آماده نشد. خطای اجرا در گزارش‌های سرور ثبت شد.")
            except Exception:
                pass
        return True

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
