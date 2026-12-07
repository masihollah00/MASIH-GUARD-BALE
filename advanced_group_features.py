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


def create_daily_report_card(title, report_date, messages, active_users, hourly, top_chatters=None):
    top_chatters = list(top_chatters or [])[:3]
    width, height = 1200, 760
    image = Image.new("RGB", (width, height), "#090D18")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((24, 24, width-24, height-24), radius=34, fill="#111A2B", outline="#39D8D0", width=3)
    draw.text((width-65, 60), _shape("گزارش روزانهٔ فعالیت گروه"), font=_font(34, True), fill="#F4F7FF", anchor="ra")
    draw.text((width-65, 116), _shape(str(title)[:48]), font=_font(26, True), fill="#48DED4", anchor="ra")
    draw.text((width-65, 166), _shape(f"بازهٔ گزارش: {report_date} | زمان ارسال: ۰۰:۰۰"), font=_font(18), fill="#B9C5D8", anchor="ra")
    cards = [
        (55, 225, 390, 350, "تعداد پیام‌ها", f"{messages:,}", "#49DED4"),
        (430, 225, 765, 350, "تعداد اعضای فعال", f"{active_users:,}", "#B59BFF"),
        (805, 225, 1145, 350, "ساعت اوج فعالیت", f"{hourly.index(max(hourly)):02d}:00" if any(hourly) else "داده‌ای نیست", "#FFD27A"),
    ]
    for x1, y1, x2, y2, label, value, accent in cards:
        draw.rounded_rectangle((x1, y1, x2, y2), radius=22, fill="#18243A", outline=accent, width=2)
        draw.text((x2-22, y1+22), _shape(label), font=_font(19), fill="#C5D0E2", anchor="ra")
        draw.text((x2-22, y1+62), value, font=_font(35, True), fill=accent, anchor="ra")
    draw.text((width-65, 382), _shape("سه عضو پُرفعال در این بازه"), font=_font(21, True), fill="#F4F7FF", anchor="ra")
    if top_chatters:
        for index, member in enumerate(top_chatters):
            y = 418 + index * 38
            display = str(member.get("name") or "عضو")[:28]
            username = str(member.get("username") or "").strip()
            label = display + (f" (@{username})" if username else "")
            draw.text((width-70, y), _shape(f"{index + 1}. {label}"), font=_font(17, True), fill="#DCE8F5", anchor="ra")
            draw.text((75, y), _shape(f"{int(member.get('messages') or 0):,} پیام"), font=_font(16), fill="#49DED4", anchor="la")
    else:
        draw.text((width-70, 430), _shape("در این بازه پیامی ثبت نشده است."), font=_font(16), fill="#B9C5D8", anchor="ra")
    draw.text((width-65, 548), _shape("توزیع پیام‌ها در طول شبانه‌روز"), font=_font(21, True), fill="#F4F7FF", anchor="ra")
    chart_left, chart_top, chart_right, chart_bottom = 65, 585, 1135, 700
    draw.line((chart_left, chart_bottom, chart_right, chart_bottom), fill="#52627A", width=2)
    maximum = max(hourly) if hourly and max(hourly) > 0 else 1
    slot = (chart_right-chart_left)/24
    for hour, total in enumerate(hourly):
        bar_h = int((chart_bottom-chart_top-12) * total / maximum)
        x1 = int(chart_left + hour*slot + 5)
        x2 = int(chart_left + (hour+1)*slot - 5)
        draw.rounded_rectangle((x1, chart_bottom-bar_h, x2, chart_bottom), radius=5, fill="#38CFC8" if total else "#26364E")
        if hour % 3 == 0:
            draw.text(((x1+x2)//2, chart_bottom+9), f"{hour:02d}", font=_font(12), fill="#C5D0E2", anchor="ma")
    draw.text((width-65, 735), _shape("این آمار فقط بر پایهٔ پیام‌های دریافت‌شده و ثبت‌شده توسط ربات است."), font=_font(15), fill="#9AAAC2", anchor="ra")
    draw.text((65, 735), _shape("『 Masih Hackring 』"), font=_font(15, True), fill="#39D8D0", anchor="la")
    handle, path = tempfile.mkstemp(prefix="mg-daily-", suffix=".png")
    os.close(handle)
    image.save(path, format="PNG", optimize=True)
    return path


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
    messages, active_users, hourly = _report_metrics(chat_id, start_utc, end_utc)
    top_chatters = _top_chatters(chat_id, start_utc, end_utc, limit=3)
    title = _group_title(chat_id)
    path = create_daily_report_card(title, start_local.strftime("%Y/%m/%d"), messages, active_users, hourly, top_chatters)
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
