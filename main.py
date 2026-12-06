"""MASIH GUARD BALE — independent Bale bot polling entry point."""
import logging
import time
import requests
import html
import os
import signal
import json
import re

from bale_api import BaleClient
from calendar_service import format_today, observance_image_url
from config import (
    TOKEN, OWNER_ID, OWNER_USERNAME, POLL_TIMEOUT, TIMEZONE,
    AI_API_KEY, AI_BASE_URL, AI_MODEL,
)
from fortune_service import create_fortune_card
from database import (
    init_db, upsert_user, start_trial_once, access_status,
    grant_access, grant_group_access, log_action, connect,
    add_bot_admin, remove_bot_admin, is_bot_admin, list_bot_admins,
    get_group_settings, set_group_settings,
    get_poll_offset, set_poll_offset,
)
from mafia_engine import (
    init_mafia_db, handle_callback as handle_mafia_callback,
    handle_message as handle_mafia_message, tick as mafia_tick,
)
from moderation_service import handle_group_message, handle_private_font_message, handle_font_request, handle_font_callback, ensure_group_trial, is_group_admin, moderate_group_content
from bio_service import handle_bio_request
from assistant_service import knowledge_text, detect_mafia_start, normalize, local_answer
from games import handle_callback as handle_games_callback, start_game as handle_games_message
from extended_games import handle_callback as handle_extended_games_callback, handle_message as handle_extended_games_message, menu as extended_games_menu, keyboard as extended_games_keyboard
from media_service import handle_callback as handle_media_callback, handle_message as handle_media_message
from channel_service import handle_channel_post, owner_channel_command
from bot_responder import extract_addressed_text, reply_for_text
from group_controls import handle_group_control_message
from group_tools_service import record_group_activity, handle_group_tools_message, handle_group_tools_callback
from group_access import handle_admin_command as handle_group_access_admin_command, check_member_access, record_new_members, register_group
from economy_market_service import init_economy_market, handle_economy_market_message, panel_content
from support_service import init_support, handle_support_message, handle_support_callback, support_panel
from feature_catalog import free_panel_text, vip_page_text, vip_page_keyboard
from advanced_group_features import handle_alias_admin_command, run_daily_reports
from miniapp_service import parse_game_launch
from minesweeper_game import handle_callback as handle_minesweeper_callback
from free_arcade import handle_callback as handle_free_arcade_callback, launch_game as launch_free_arcade_game, menu_text as free_arcade_menu_text, keyboard as free_arcade_keyboard
from command_aliases import persian_help_text as _persian_help_text

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
log = logging.getLogger("masih-guard-bale")
HEALTH_STATE = {
    "last_poll": time.monotonic(),
    "last_error": "",
    "updates": 0,
    "last_update_id": None,
    "last_update_kind": "",
}
SHUTDOWN_REQUESTED = False


def request_shutdown(signum, _frame):
    global SHUTDOWN_REQUESTED
    SHUTDOWN_REQUESTED = True
    log.warning("Shutdown signal received (%s); finishing current update", signum)


class HealthHandler(__import__("http.server", fromlist=["BaseHTTPRequestHandler"]).BaseHTTPRequestHandler):
    """Minimal HTTP health endpoint required by Render Web Services."""

    def do_GET(self):
        route = self.path.split("?", 1)[0]
        if route in ("/miniapp", "/miniapp/"):
            try:
                app_path = os.path.join(os.path.dirname(__file__), "miniapp", "index.html")
                with open(app_path, "rb") as app_file:
                    body = app_file.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                self.send_response(503)
                self.end_headers()
                self.wfile.write(b"mini app unavailable")
            return
        if route not in ("/", "/health", "/healthz"):
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"not found")
            return
        age = time.monotonic() - HEALTH_STATE["last_poll"]
        healthy = age < 180
        body = (
            ('{"ok":true,"service":"MASIH-GUARD-BALE","status":"running","poll_age_seconds":%d,"updates":%d}'
             % (int(age), int(HEALTH_STATE["updates"]))).encode("utf-8")
            if healthy else
            ('{"ok":false,"service":"MASIH-GUARD-BALE","status":"poll_stale","poll_age_seconds":%d}'
             % int(age)).encode("utf-8")
        )
        self.send_response(200 if healthy else 503)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def start_health_server():
    from http.server import ThreadingHTTPServer
    port = int(os.getenv("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    thread = __import__("threading").Thread(
        target=server.serve_forever,
        name="render-health-server",
        daemon=True,
    )
    thread.start()
    log.info("Render health server listening on 0.0.0.0:%s", port)
    return server


# Bale Web Apps require a public HTTPS URL; the private Wispbyte host address is not a valid Web App URL.
MINI_APP_BASE_URL = (os.getenv("MINI_APP_URL") or os.getenv("RENDER_EXTERNAL_URL") or "https://masih-guard-bale.onrender.com").strip().rstrip("/")
MINI_APP_URL = (
    MINI_APP_BASE_URL
    if MINI_APP_BASE_URL.endswith("/miniapp")
    else MINI_APP_BASE_URL + "/miniapp"
) + "/"

BRAND = "『 Masih Hackring 』"
BOT_DISPLAY_NAME = "مدیریت گروه | 𝑴𝒂𝒔𝒊𝒉 𝑯𝒂𝒄𝒌𝒆𝒓𝒊𝒏𝒈"
CREATOR_ID = "@masih_Hack"
# Bale-native profile URL so the button opens the creator's private chat/profile.
CREATOR_PROFILE = "https://ble.ir/masih_Hack"
CREATOR_WEBSITE = "https://masihollah00.github.io/neon-portfolio/"
# Configure this only after the actual Bale seller account is confirmed.
SELLER_PROFILE = os.getenv("SELLER_PROFILE_URL", "").strip() or CREATOR_PROFILE
BALE_BOT_USERNAME = "@Masihgardbot"
PUBLIC_PANEL_KEYBOARD = {
    "keyboard": [[{"text": "پنل"}]],
    "resize_keyboard": True,
    "one_time_keyboard": False,
}
PUBLIC_PANEL_TEXT = (
    "<b>مدیریت گروه | 𝑴𝒂𝒔𝒊𝒉 𝑯𝒂𝒄𝒌𝒆𝒓𝒊𝒏𝒈</b>\n"
    "━━━━━━━━━━━━━━━━━━━━\n"
    "به مرکز خدمات ربات خوش آمدی. از دکمه‌های زیر بخش موردنظرت را انتخاب کن.\n"
    "『 Masih Hackring 』"
)
PANEL_INLINE_KEYBOARD = {
    "inline_keyboard": [
        [{"text": "👤 حساب کاربری", "callback_data": "mg:account"}, {"text": "🎮 مرکز بازی‌ها", "callback_data": "mg:games"}],
        [{"text": "🛡️ مدیریت گروه", "callback_data": "mg:group"}, {"text": "🧰 ابزارهای کاربردی", "callback_data": "mg:tools"}],
        [{"text": "✍️ ۲۰۰ سبک نوشتاری", "callback_data": "mg:fonts"}, {"text": "🎧 مرکز رسانه", "callback_data": "mg:media"}],
        [{"text": "📢 مدیریت کانال", "callback_data": "mg:channel"}, {"text": "🚪 محافظ ورود", "callback_data": "mg:entry"}],
        [{"text": "🔞 محافظ محتوای گروه", "callback_data": "mg:moderation"}, {"text": "🤖 گفت‌وگو با ربات", "callback_data": "mg:assistant"}],
        [{"text": "🎭 بازی مافیا", "callback_data": "mg:mafia"}, {"text": "🔮 فال تصویری", "callback_data": "mg:fortune"}],
        [{"text": "📅 تقویم و مناسبت‌ها", "callback_data": "mg:calendar"}, {"text": "📚 راهنمای کامل", "callback_data": "mg:help"}],
        [{"text": "👑 پنل مالک و مدیریت", "callback_data": "mg:owner"}, {"text": "📋 فهرست همه فرمان‌ها", "callback_data": "mg:commands"}],
        [{"text": "👥 گروه‌های ثبت‌شده", "callback_data": "mg:groups"}],
        [{"text": "💎 الماس", "callback_data": "mg:diamonds"}, {"text": "👑 VIP", "callback_data": "mg:vip"}],
        [{"text": "📊 بازار", "callback_data": "mg:market"}, {"text": "🎧 پشتیبانی", "callback_data": "mg:support"}],
        [{"text": "🆓 امکانات رایگان", "callback_data": "mg:free"}, {"text": "👑 کاتالوگ ۲۰۰ VIP", "callback_data": "mg:vip_catalog"}],
        *([[{"text": "📱 مینی‌اپ MASIH GUARD", "web_app": {"url": MINI_APP_URL}}]] if MINI_APP_URL else []),
        [{"text": "🌐 وب‌سایت رسمی سازنده", "url": CREATOR_WEBSITE}],
        [{"text": "✉️ پیوی سازنده و کدنویس", "url": CREATOR_PROFILE}],
        [{"text": "🛍️ پیوی فروشنده و سفارش VIP", "url": CREATOR_PROFILE}],
    ]
}
PANEL_BACK_KEYBOARD = {"inline_keyboard": [[{"text": "بازگشت به صفحه قبل", "callback_data": "mg:back"}]]}

def _panel_role(bot, chat, sender):
    """Return the least-privileged panel role for this exact chat context."""
    uid = sender.get("id")
    if uid is None:
        return None
    username = str(sender.get("username") or sender.get("user_name") or "").lstrip("@").casefold()
    if ((OWNER_ID and str(uid) == str(OWNER_ID))
            or (OWNER_USERNAME and username == str(OWNER_USERNAME).lstrip("@").casefold())):
        return "owner"
    if is_bot_admin(uid):
        return "bot_admin"
    if chat.get("type") in ("group", "supergroup") and _panel_request_allowed(bot, chat, sender):
        return "group_admin"
    return "public"


def _panel_home_text(role):
    if role == "group_admin":
        return (
            "<b>🛡️ MASIH GUARD | پنل اختصاصی مدیر گروه</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "مدیریت همین گروه؛ دسترسی مدیر بودن شما تأیید شده است. برای اجرای بعضی عملیات، ربات باید مجوز لازم را داشته باشد.\n"
            "『 Masih Hackring 』"
        )
    if role == "bot_admin":
        return (
            "<b>🛡️ MASIH GUARD | پنل مدیر ربات</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "ابزارهای مجاز اپراتوری، پشتیبانی و آمار؛ تنظیمات مخصوص مالک اصلی در دسترس نیست.\n"
            "『 Masih Hackring 』"
        )
    return PUBLIC_PANEL_TEXT


def _group_dashboard_text(bot, chat):
    """Build a truthful, per-group health and configuration summary."""
    from datetime import datetime, timezone, timedelta
    from moderation_rules import RULES, enabled_flags
    from database import get_group_settings
    chat_id = chat.get("id")
    title = html.escape(str(chat.get("title") or "گروه بدون نام"))
    flags = enabled_flags(get_group_settings(chat_id))
    enabled_count = sum(1 for value in flags.values() if value)
    member_count = active_count = 0
    try:
        from group_tools_service import _ensure
        _ensure()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        with connect() as db:
            row = db.execute(
                "SELECT COUNT(*) AS total, SUM(CASE WHEN last_seen>=? THEN 1 ELSE 0 END) AS active "
                "FROM mg_group_members WHERE chat_id=?",
                (cutoff, str(chat_id)),
            ).fetchone()
        member_count = int(row["total"] or 0)
        active_count = int(row["active"] or 0)
    except Exception:
        log.exception("Could not load group dashboard activity metrics")
    bot_status = "نامشخص"
    bot_is_admin = False
    bot_member = None
    try:
        bot_id = str(TOKEN).split(":", 1)[0].strip()
        if bot_id.isdigit():
            bot_member = bot.get_chat_member(chat_id, int(bot_id))
            bot_is_admin = _panel_status_is_admin(bot_member)
            raw_status = (bot_member or {}).get("status") or (bot_member or {}).get("role") or ""
            if isinstance(raw_status, dict):
                raw_status = raw_status.get("status") or raw_status.get("name") or ""
            bot_status = str(raw_status) or ("مدیر" if bot_is_admin else "عضو")
    except Exception:
        log.info("Could not verify bot role for group dashboard", exc_info=True)
    bot_line = "🟢 مدیر گروه" if bot_is_admin else ("🟠 وضعیت ربات قابل بررسی نیست" if bot_status == "نامشخص" else "🔴 ربات مدیر گروه نیست")
    permissions = {
        "can_delete_messages": "حذف پیام",
        "can_restrict_members": "سکوت و مسدودسازی اعضا",
        "can_invite_users": "مدیریت دعوت",
        "can_pin_messages": "سنجاق پیام",
        "can_change_info": "تغییر اطلاعات گروه",
    }
    permission_lines = []
    for key, label in permissions.items():
        granted = bool((bot_member or {}).get(key)) if isinstance(bot_member, dict) else False
        permission_lines.append(f"{'🟢' if granted else '🔴'} {label}")
    permission_text = "\n".join(permission_lines) if bot_is_admin else "برای بررسی مجوزهای جزئی، ربات باید مدیر گروه باشد."
    return (
        "<b>📊 داشبورد مدیریتی گروه</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👥 <b>گروه:</b> {title}\n"
        f"🆔 <b>شناسه:</b> <code>{html.escape(str(chat_id))}</code>\n"
        f"🤖 <b>دسترسی ربات:</b> {bot_line}\n"
        f"🛡️ <b>محافظ‌های فعال:</b> {enabled_count} از {len(RULES)}\n"
        f"👤 <b>اعضای مشاهده‌شده:</b> {member_count}\n"
        f"🟢 <b>فعال در ۷ روز اخیر:</b> {active_count}\n\n"
        "<b>بررسی مجوزهای ربات:</b>\n"
        f"{permission_text}\n\n"
        "<b>نکته:</b> برای خوشامد و آمار، دریافت پیام‌های اعضا را در تنظیمات ربات مجاز کن. "
        "آمار فقط از زمان حضور و دریافت پیام توسط ربات محاسبه می‌شود."
    )


def _group_vip_text(chat_id):
    """Show the actual group entitlement and the real VIP benefits tied to it."""
    from datetime import datetime, timezone
    from advanced_group_features import group_vip_active, alias_limit
    active = group_vip_active(chat_id)
    with connect() as db:
        row = db.execute("SELECT access_until FROM groups WHERE chat_id=?", (str(chat_id),)).fetchone()
    until_text = "ثبت نشده"
    if row and row["access_until"]:
        try:
            until = datetime.fromisoformat(str(row["access_until"]))
            if until.tzinfo is None:
                until = until.replace(tzinfo=timezone.utc)
            until_text = until.astimezone(TIMEZONE).strftime("%Y/%m/%d %H:%M")
        except (TypeError, ValueError):
            until_text = "تاریخ نامعتبر"
    status = "🟢 فعال" if active else "⚪ فعال نیست"
    report = "فعال؛ ارسال به زمان‌بند گزارش روزانه وابسته است." if active else "ویژهٔ گروه‌های دارای اشتراک VIP است."
    return (
        "<b>👑 وضعیت VIP همین گروه</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"وضعیت: <b>{status}</b>\n"
        f"اعتبار تا: <b>{html.escape(until_text)}</b>\n"
        f"ظرفیت نام‌های سفارشی: <b>{alias_limit(chat_id)}</b>\n\n"
        "<b>امکانات مرتبط با VIP گروه:</b>\n"
        "• گزارش تصویری روزانهٔ فعالیت گروه\n"
        "• ظرفیت بیشتر برای نام‌های سفارشی فرمان‌ها\n"
        "• آمار تحلیلی بر پایهٔ پیام‌های ثبت‌شده\n\n"
        f"📈 گزارش روزانه: {report}\n"
        "برای فعال‌سازی یا تمدید، از پشتیبانی پیام بده؛ وضعیت اشتراک فقط پس از ثبت واقعی در سیستم تغییر می‌کند."
    )



START_MESSAGE_DEFAULT = (
    "سلام {name} عزیز! 👋\n"
    "به <b>MASIH GUARD BALE</b> خوش آمدی.\n"
    "📅 {weekday} | هفته {week} | {date}\n"
    "⏰ ساعت ورود: {time}\n"
    "🆔 شناسه: <code>{id}</code>\n"
    "💎 وضعیت دسترسی: {access}\n\n"
    "برای مشاهده امکانات، پنل را باز کن.\n"
    "『 Masih Hackring 』"
)


def _runtime_setting(key, default=""):
    try:
        with connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", ("runtime:" + key,)).fetchone()
        return str(row["value"]) if row else default
    except Exception:
        log.exception("Could not read runtime setting %s", key)
        return default


def _set_runtime_setting(key, value):
    with connect() as db:
        db.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            ("runtime:" + key, str(value)),
        )


def _render_start_message(sender, until=None, template_override=None):
    from datetime import datetime
    now = datetime.now(TIMEZONE)
    weekdays = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")
    first = str(sender.get("first_name") or "دوست")
    last = str(sender.get("last_name") or "")
    full_name = " ".join(x for x in (first, last) if x).strip()
    username = str(sender.get("username") or "").strip()
    access = (f"فعال تا {until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}" if until else "دسترسی مالک اصلی: فعال")
    values = {
        "name": html.escape(full_name),
        "username": html.escape("@" + username if username else "ثبت نشده"),
        "id": html.escape(str(sender.get("id") or "")),
        "date": now.strftime("%Y/%m/%d"),
        "time": now.strftime("%H:%M:%S"),
        "weekday": weekdays[now.weekday()],
        "week": str(now.isocalendar().week),
        "access": html.escape(access),
    }
    template = template_override if template_override is not None else _runtime_setting("start_text", START_MESSAGE_DEFAULT)
    rendered = html.escape(template)
    rendered = rendered.replace("&lt;b&gt;", "<b>").replace("&lt;/b&gt;", "</b>")
    rendered = rendered.replace("&lt;code&gt;", "<code>").replace("&lt;/code&gt;", "</code>")
    for key, value in values.items():
        rendered = rendered.replace("{" + key + "}", value)
    return rendered


def _panel_home_keyboard(bot, chat, sender):
    role = _panel_role(bot, chat, sender)
    mini_row = [[{"text": "📱 مینی‌اپ MASIH GUARD", "web_app": {"url": MINI_APP_URL}}]]
    official_rows = [
        [{"text": "🌐 وب‌سایت رسمی سازنده", "url": CREATOR_WEBSITE}],
        [{"text": "✉️ پیوی سازنده و کدنویس", "url": CREATOR_PROFILE}],
    ]
    if SELLER_PROFILE:
        official_rows.append([{"text": "🛍️ پیوی فروشنده و سفارش VIP", "url": SELLER_PROFILE}])
    if role == "group_admin":
        rows = [
            [{"text": "📊 داشبورد و سلامت گروه", "callback_data": "mg:group_dashboard"}],
            [{"text": "🛡️ مدیریت و تنظیمات همین گروه", "callback_data": "mg:group"}],
            [{"text": "🔞 محافظ محتوا و ضداسپم", "callback_data": "mg:moderation"}],
            [{"text": "🚪 محافظ ورود و عضویت", "callback_data": "mg:entry"}],
            [{"text": "👥 ابزار اعضا و آمار گروه", "callback_data": "mg:group_tools"}],
            [{"text": "👑 وضعیت و امکانات VIP گروه", "callback_data": "mg:group_vip"}],
            [{"text": "🎮 مرکز بازی‌ها", "callback_data": "mg:games"}],
            [{"text": "🎭 بازی مافیا", "callback_data": "mg:mafia"}],
            [{"text": "✍️ سبک‌های نوشتاری", "callback_data": "mg:fonts"}],
            [{"text": "🎧 مرکز رسانه گروه", "callback_data": "mg:media"}],
            [{"text": "📅 تقویم و مناسبت‌ها", "callback_data": "mg:calendar"}],
            [{"text": "📚 راهنمای کامل", "callback_data": "mg:help"}],
            [{"text": "🆓 امکانات رایگان", "callback_data": "mg:free"}],
            [{"text": "👑 اشتراک VIP گروه", "callback_data": "mg:vip"}],
            [{"text": "🎧 پشتیبانی", "callback_data": "mg:support"}],
        ]
    elif role == "bot_admin":
        rows = [
            [{"text": "👤 حساب کاربری", "callback_data": "mg:account"}],
            [{"text": "📂 گروه‌های ثبت‌شده", "callback_data": "mg:groups"}],
            [{"text": "📊 آمار کاربران و گروه‌ها", "callback_data": "mg:owner_stats"}],
            [{"text": "🎮 مرکز بازی‌ها", "callback_data": "mg:games"}],
            [{"text": "🧰 ابزارهای کاربردی", "callback_data": "mg:tools"}],
            [{"text": "💎 الماس و VIP", "callback_data": "mg:diamonds"}],
            [{"text": "📊 بازار", "callback_data": "mg:market"}],
            [{"text": "🎧 پشتیبانی", "callback_data": "mg:support"}],
            [{"text": "📚 راهنمای کامل", "callback_data": "mg:help"}],
        ]
    elif role == "owner":
        rows = [
            [{"text": "📊 داشبورد و آمار زنده", "callback_data": "mg:owner_dashboard"}],
            [{"text": "🛡️ امنیت و مدیریت گروه‌ها", "callback_data": "mg:group"}, {"text": "📂 فهرست گروه‌ها", "callback_data": "mg:groups"}],
            [{"text": "👥 مدیریت کاربران", "callback_data": "mg:owner_users"}, {"text": "👑 مدیران ربات", "callback_data": "mg:owner_admins"}],
            [{"text": "📢 مدیریت پیشرفته کانال", "callback_data": "mg:channel"}],
            [{"text": "💎 اقتصاد، الماس و VIP", "callback_data": "mg:diamonds"}, {"text": "🛍️ کاتالوگ VIP", "callback_data": "mg:vip_catalog"}],
            [{"text": "🎮 بازی‌ها و سرگرمی", "callback_data": "mg:games"}, {"text": "🧰 ابزارهای پیشرفته", "callback_data": "mg:tools"}],
            [{"text": "🤖 دستیار و هوش مصنوعی", "callback_data": "mg:assistant"}, {"text": "🎧 پشتیبانی", "callback_data": "mg:support"}],
            [{"text": "📝 مدیریت متن‌های استارت و پیام‌ها", "callback_data": "mg:texts"}],
            [{"text": "📜 گزارش عملیات مدیران", "callback_data": "mg:owner_logs"}],
            [{"text": "⚙️ تنظیمات ذخیره‌شده", "callback_data": "mg:owner_settings"}],
            [{"text": "🩺 سلامت و خطاهای سرویس", "callback_data": "mg:owner_services"}],
            [{"text": "📚 راهنمای امکانات و فهرست فرمان‌ها", "callback_data": "mg:commands"}],
        ]
    else:
        rows = [
            [{"text": "👤 حساب کاربری", "callback_data": "mg:account"},
             {"text": "🎮 مرکز بازی‌ها", "callback_data": "mg:games"}],
            [{"text": "✍️ سبک‌های نوشتاری", "callback_data": "mg:fonts"},
             {"text": "🧰 ابزارهای کاربردی", "callback_data": "mg:tools"}],
            [{"text": "🤖 گفت‌وگو با ربات", "callback_data": "mg:assistant"},
             {"text": "📅 تقویم و مناسبت‌ها", "callback_data": "mg:calendar"}],
            [{"text": "🔮 سرگرمی و فال", "callback_data": "mg:fortune"},
             {"text": "📚 راهنمای کامل", "callback_data": "mg:help"}],
            [{"text": "💎 الماس", "callback_data": "mg:diamonds"},
             {"text": "👑 اشتراک ویژه", "callback_data": "mg:vip"}],
            [{"text": "📊 بازار", "callback_data": "mg:market"},
             {"text": "🎧 پشتیبانی", "callback_data": "mg:support"}],
            [{"text": "🆓 امکانات رایگان", "callback_data": "mg:free"},
             {"text": "👑 فهرست امکانات ویژه", "callback_data": "mg:vip_catalog"}],
            [{"text": "📋 فهرست فرمان‌های فارسی", "callback_data": "mg:commands"}],
        ]
    return {"inline_keyboard": rows + mini_row + official_rows}

HELP = """🛡 <b>MASIH GUARD BALE | راهنمای جامع</b>
<code>『 Masih Hackring 』</code>
━━━━━━━━━━━━━━━━━━
👑 <b>سازنده:</b> <a href="https://t.me/masih_Hack">@masih_Hack</a>\n🌐 <b>وب‌سایت سازنده:</b> <a href="https://masihollah00.github.io/neon-portfolio/">NEON PORTFOLIO</a>\n🤖 <b>ربات:</b> @Masihgardbot
🧠 <b>دستیار هوشمند و مرکز فرماندهی گروه</b>

<b>🚀 شروع و راهنمایی</b>
▫️ <code>/start</code> — شروع، معرفی امکانات و بررسی اعتبار
▫️ <code>/help</code> — نمایش راهنمای کامل
▫️ <code>/status</code> — وضعیت اعتبار شخصی
▫️ <code>/ping</code> — بررسی پاسخ‌گویی ربات
▫️ <code>/myid</code> — نمایش شناسه عددی حساب برای تنظیم امن مالکیت

<b>🛡 امنیت و پاک‌سازی خودکار گروه</b>
▫️ حذف پیام‌های دارای اشاره به محتوای بزرگسال و نامناسب
▫️ حذف توهین و الفاظ نامناسب
▫️ حذف تبلیغات و لینک‌های تبلیغاتی
▫️ ضدتکرار: حذف پیام یکسان از همان کاربر در بازه ۲۰ ثانیه
▫️ ضدفلود: محدودسازی ارسال بیش از ۸ پیام در ۶ ثانیه از یک کاربر
▫️ جوین اجباری کانال با بررسی عضویت و کش کوتاه‌مدت؛ در اختلال API به‌صورت fail-open
▫️ شرط دعوت ۱ تا ۳ عضو، فقط با فعال‌سازی مدیر گروه و با ثبت دعوت‌های جدید
▫️ فیلتر متن و کپشن پیام‌ها پیش از اجرای فرمان‌ها
▫️ بررسی تصویری عکس و نمونه‌فریم‌های ویدئو با مدل بینایی؛ نیازمند AI_API_KEY و مدل بینایی فعال
▫️ ویدئو به‌صورت نمونه‌برداری از چند لحظه بررسی می‌شود، نه تک‌تک فریم‌ها

<b>🛡 مدیریت گروه</b>
▫️ <code>پنل گروه</code> یا <code>/gpanel</code> — پنل اختصاصی مدیران و مالک همان گروه
▫️ <code>آمار گروه</code> — آمار فعالیت ثبت‌شده اعضا
▫️ روی پیام عضو ریپلای کن و <code>پین</code> بفرست — سنجاق پیام؛ <code>برداشتن پین</code> برای لغو
▫️ خوشامدگویی و خداحافظی هنگام ورود/خروج عضو؛ منشن، نام گروه و ساعت ورود؛ روشن/خاموش از پنل گروه
▫️ متن خوشامد اختصاصی هر گروه: «تنظیم خوشامد متن دلخواه»، «خوشامد پیش‌فرض»، «پیش‌نمایش خوشامد»؛ متغیرها: {name}، {group}، {time}، {date}
▫️ تگ اعضای فعال، اعضای ثبت‌شده، مدیران، مالک، اعضای عادی و تازه‌واردها از پنل؛ هر نوبت تا ۳۰ نفر و ادامه با تکرار گزینه پس از ۶۰ ثانیه
▫️ پنل و همه دکمه‌های آن در هر بار استفاده سمت سرور فقط برای مدیران/مالک همان گروه تأیید می‌شوند
▫️ روی پیام عضو ریپلای کن و <code>سکوت ۱۰</code> بفرست — سکوت ۱۰ دقیقه
▫️ <code>سکوت ۹۰</code> یا هر عدد مجاز — سکوت به دقیقه
▫️ <code>سکوت</code> — سکوت پیش‌فرض ۱۰ دقیقه
▫️ <code>رفع سکوت</code> — برداشتن محدودیت عضو
▫️ <code>بن</code> — مسدودکردن عضو با ریپلای
▫️ <code>اخراج</code> — اخراج عضو با ریپلای
▫️ <code>لینک</code> — ارسال لینک دعوت همین گروه
▫️ <code>/setjoin @ChannelUsername</code> و <code>/unsetjoin</code> — تنظیم جوین اجباری
▫️ «تنظیم جوین @نام‌کانال»، «لغو جوین» و «وضعیت جوین» — تنظیم فارسی عضویت اجباری
▫️ «تنظیم دعوت ۱» تا «تنظیم دعوت ۳»، «لغو دعوت» و «وضعیت دعوت» — شرط دعوت فارسی
▫️ «وضعیت محافظ» — وضعیت همه محافظ‌های ورود
▫️ <code>/setadd 1..3</code> و <code>/unsetadd</code> — شکل جایگزین فنی فرمان‌ها
▫️ <code>/guardstatus</code> — وضعیت محافظ ورود
▫️ <code>/joinstatus</code> و <code>/addstatus</code> — وضعیت هر شرط
▫️ <code>فونت ALI</code> یا <code>فونت MMD</code> — ۲۰۰ سبک یکتا برای هر اسم؛ هر صفحه ۱۰ نمونه با دکمه قبلی/بعدی
▫️ <code>بیو</code>، <code>بیو متوسط</code> و <code>بیو بلند</code> — یک بیوی فارسی در هر درخواست
▫️ ارسال فایل صوتی/ویدئویی به گروه — صف پخش با پخش، بعدی، فهرست و توقف صف

<b>🎮 بازی‌ها</b>
▫️ <code>/games</code> یا «بازی» — پنل دکمه‌ای بازی‌ها
▫️ بازی‌ها: دوز، حدس عدد، حدس واژه، مسابقه، زنجیره کلمات، تاس، حکم چهار نفره، پانتومیم، نقاشی پیکسلی و اسم‌وفامیل
▫️ <code>/mafia</code>، «شروع مافیا» یا «پنل مافیا» — پنل ساخت اتاق در گروه
▫️ ظرفیت مافیا: ۶، ۸ یا ۱۰ نفر؛ نقش خصوصی، شب، روز و رأی‌گیری
▫️ شروع مافیا با درخواست مالک یا مدیر تأییدشده گروه انجام می‌شود.

<b>🤖 پاسخ‌گوی داخلی خود ربات</b>
▫️ در گفت‌وگوی خصوصی به پیام‌های متنی پاسخ می‌دهد؛ برای قابلیت‌های اشتراکی /start را اجرا کن.
▫️ در گروه با «ربات ...»، اشاره به @Masihgardbot یا ریپلای به پیام ربات آن را صدا بزن.
▫️ فرمان‌ها، هویت سازنده، راهنما و قابلیت‌های ثبت‌شده را بدون سرویس هوش مصنوعی پاسخ می‌دهد.
▫️ دستیار هوش مصنوعی برای پرسش‌های عمومی هنوز فعال نیست و به AI_API_KEY نیاز دارد.

<b>✨ سرگرمی و ابزارها</b>
▫️ نوشتن <b>فال</b> — کارت تصویری سرگرمی و الهام
▫️ <code>/calendar</code> یا <code>/date</code> — تاریخ شمسی، قمری، میلادی و مناسبت‌ها

<b>👑 فرمان‌های مالک ربات</b>
▫️ <code>/panel</code> — بازکردن پنل عمومی؛ پنل مالک از دکمه اختصاصی و فقط برای مالک/مدیران مجاز
▫️ <code>/addadmin USER_ID</code> یا «افزودن ادمین USER_ID» — افزودن مدیر
▫️ <code>/removeadmin USER_ID</code> یا «حذف ادمین USER_ID» — حذف مدیر
▫️ «فهرست مدیران» — نمایش فهرست مدیران\n▫️ «افزودن مدیر» و «حذف مدیر» با شناسه یا ریپلای روی پیام کاربر\n▫️ فقط مالک اصلی با شناسه @masih_Hack اجازه اجرای این فرمان‌ها را دارد.
▫️ <code>/admins</code> یا «فهرست مدیران» — فهرست مدیران ربات
▫️ <code>/owner_stats</code> — آمار کاربران
▫️ <code>/grant USER_ID DAYS</code> — تمدید دسترسی کاربر
▫️ <code>/grant_group GROUP_ID DAYS</code> — تمدید اشتراک گروه
▫️ «فعال‌سازی ۳۰» — فعال‌سازی همان گروه برای ۳۰ روز؛ فقط مالک اصلی و فقط داخل گروه مقصد
▫️ <code>/channel_info @channel</code> — اطلاعات کانال
▫️ <code>/channel_post @channel | متن</code> — انتشار پست
▫️ <code>/channel_delete @channel MESSAGE_ID</code> — حذف پست
▫️ <code>/channel_pin @channel MESSAGE_ID</code> و <code>/channel_unpin @channel</code> — مدیریت سنجاق

<b>💎 MASIH DIAMOND و پاداش‌ها</b>
▫️ شروع اول: ۵۰ الماس؛ فقط یک‌بار برای هر شناسه
▫️ هر دعوت موفق و ثبت‌نشده: ۵۰ الماس برای معرف
▫️ پاداش روزانه: ۵ الماس، یک‌بار در هر روز
▫️ /diamonds، /daily، /referral، /diamondhistory
▫️ /tip USER_ID AMOUNT — انتقال الماس بین کاربران
▫️ /diamondtop — رتبه‌بندی دارندگان الماس
▫️ /gift USER_ID AMOUNT — هدیه الماس فقط توسط مالک
▫️ /buyvip 30، /buyvip 60، /buyvip 90 — خرید VIP با الماس
▫️ /support — ثبت درخواست پشتیبانی، VIP، قابلیت یا گزارش مشکل

<b>👑 اشتراک‌های VIP</b>
▫️ ۳۰ روز: ۳۰٬۰۰۰ تومان | ۶۰ روز: ۶۰٬۰۰۰ تومان | ۹۰ روز: ۹۰٬۰۰۰ تومان
▫️ /vip و سپس /vip 30، /vip 60 یا /vip 90
▫️ /buyvip 30، /buyvip 60 یا /buyvip 90 — خرید با ۴۰۰/۶۰۰/۸۰۰ الماس
▫️ /buyvip 30، /buyvip 60 یا /buyvip 90 — خرید اشتراک با ۴۰۰/۶۰۰/۸۰۰ الماس
▫️ درخواست‌ها در پیوی ثبت می‌شوند؛ مالک با /viporders بررسی، با /vipapprove ID تأیید و با /vipreject ID رد می‌کند.
▫️ پرداخت آنلاین زرین‌پال هنوز متصل نیست؛ فعال‌سازی فقط پس از بررسی و تأیید مالک انجام می‌شود.

<b>📊 بازار زنده</b>
▫️ /market — فهرست TON، BTC، ETH، طلای جهانی و نرخ مرجع USD/EUR
▫️ /market ton، /market btc، /market eth، /market gold، /market usd
▫️ قیمت‌ها از API دریافت می‌شوند؛ اگر منبع پاسخ ندهد، عدد حدسی نمایش داده نمی‌شود.
▫️ نرخ دلار آزاد و طلای ۱۸ عیار ایران تا زمان اتصال منبع معتبر تومانی ارائه نمی‌شود.

<b>🎟️ اشتراک</b>
▫️ هر حساب و هر گروه یک دوره رایگان مستقل ۳روزه دارد.
▫️ خروج و ورود اعضا زمان اشتراک گروه را از نو شروع نمی‌کند.
▫️ اعتبار شخصی و اعتبار گروه دو سیستم جداگانه‌اند.

<b>🎧 مرکز پشتیبانی</b>
▫️ /support — ثبت درخواست VIP، فعال‌سازی قابلیت، گزارش مشکل یا درخواست عمومی
▫️ /supporttickets — مشاهده صف درخواست‌ها توسط مالک
▫️ /supportreply ID متن — پاسخ به کاربر
▫️ /supportclose ID — بستن درخواست
▫️ /supportvip ID DAYS — فعال‌سازی VIP کاربر پس از بررسی
▫️ /supportgroup ID GROUP_ID DAYS — تمدید گروه پس از بررسی

<b>📚 وضعیت امکانات</b>
▫️ مدیریت گروه، فونت ۲۰۰تایی، تقویم، فال تصویری و دستیار متنی در سورس پیاده‌سازی شده‌اند.
▫️ موتور مافیای درون‌گروهی پیاده‌سازی شده؛ اجرای زنده API بله هنوز نیازمند تست گروه واقعی است.
▫️ چهار بازی حکم، پانتومیم، نقاشی پیکسلی و اسم‌وفامیل موتور اجرایی دارند؛ حکم فقط سرگرمی بدون شرط‌بندی و جایزه مالی است.
▫️ پخش رسانه از فایل‌های ارسالی اعضا و صف گروه استفاده می‌کند؛ مکث/جست‌وجوی زمانی در فایل ارسال‌شده توسط API بله پشتیبانی نمی‌شود.
▫️ بررسی تصویری بدون AI_API_KEY یا در صورت نبود مدل بینایی/FFmpeg فعال نیست.
▫️ مدیریت کانال شامل انتشار، اطلاعات، حذف، سنجاق و پاک‌سازی پست‌های دریافتی است؛ ربات باید مدیر کانال و دارای مجوزهای لازم باشد.

━━━━━━━━━━━━━━━━━━
<code>『 Masih Hackring 』</code> | <b>GLOBAL GUARD</b>
👑 سازنده: <a href="https://t.me/masih_Hack">@masih_Hack</a>
💬 <b>ربات بهتر از این دیدید؟ بگید؛ همین ربات رو بهتون می‌دم!</b>"""


HELP = _persian_help_text()


# Keep one main panel message per chat during the running process.
# Repeated taps on the persistent "پنل" button reuse this message instead of
# creating an unlimited stack of identical menus.
PANEL_MESSAGE_IDS = {}
PANEL_MESSAGE_SECTIONS = {}
PANEL_MESSAGE_OWNERS = {}

PANEL_AUX_MESSAGE_IDS = {}

PANEL_HISTORY = {}
PANEL_SESSIONS = {}


def _load_panel_session(chat_id, message_id):
    """Load navigation state bound to one exact panel message."""
    key = f"{chat_id}:{message_id}"
    if key in PANEL_SESSIONS:
        return dict(PANEL_SESSIONS[key])
    try:
        import json
        with connect() as db:
            row = db.execute(
                "SELECT value FROM settings WHERE key=?",
                ("panel_session:" + key,),
            ).fetchone()
        session = json.loads(row["value"]) if row and row["value"] else {}
        if not isinstance(session, dict):
            session = {}
        session.setdefault("section", "home")
        session.setdefault("controller_id", None)
        session.setdefault("history", [])
        session["history"] = [str(x) for x in session["history"] if isinstance(x, str)][-30:]
        PANEL_SESSIONS[key] = session
        return dict(session)
    except Exception:
        log.exception("Could not load panel session")
        return {}


def _save_panel_session(chat_id, message_id, **updates):
    """Persist independent state for each panel, so newer panels do not invalidate older ones."""
    key = f"{chat_id}:{message_id}"
    session = _load_panel_session(chat_id, message_id)
    session.update(updates)
    session.setdefault("section", "home")
    session.setdefault("controller_id", None)
    session.setdefault("history", [])
    session["history"] = [str(x) for x in session["history"] if isinstance(x, str)][-30:]
    PANEL_SESSIONS[key] = session
    try:
        import json
        with connect() as db:
            db.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("panel_session:" + key, json.dumps(session, ensure_ascii=False)),
            )
    except Exception:
        log.exception("Could not persist panel session")


def _load_panel_history(chat_id):
    key = str(chat_id)
    if key in PANEL_HISTORY:
        return list(PANEL_HISTORY[key])
    try:
        import json
        with connect() as db:
            row = db.execute(
                "SELECT value FROM settings WHERE key=?",
                ("panel_history:" + key,),
            ).fetchone()
        history = json.loads(row["value"]) if row and row["value"] else []
        if not isinstance(history, list):
            history = []
        history = [str(item) for item in history if isinstance(item, str)]
        PANEL_HISTORY[key] = history[-30:]
        return list(PANEL_HISTORY[key])
    except Exception:
        log.exception("Could not load panel navigation history")
        return []


def _save_panel_history(chat_id, history):
    key = str(chat_id)
    import json
    clean = [str(item) for item in history if item][-30:]
    PANEL_HISTORY[key] = clean
    try:
        with connect() as db:
            db.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("panel_history:" + key, json.dumps(clean, ensure_ascii=False)),
            )
    except Exception:
        log.exception("Could not persist panel navigation history")


def _clear_panel_history(chat_id):
    key = str(chat_id)
    PANEL_HISTORY.pop(key, None)
    try:
        with connect() as db:
            db.execute("DELETE FROM settings WHERE key=?", ("panel_history:" + key,))
    except Exception:
        log.exception("Could not clear panel navigation history")


def _load_panel_aux_message(chat_id):
    key = str(chat_id)
    if key in PANEL_AUX_MESSAGE_IDS:
        return PANEL_AUX_MESSAGE_IDS[key]
    try:
        with connect() as db:
            row = db.execute(
                "SELECT value FROM settings WHERE key=?",
                ("panel_aux_message:" + key,),
            ).fetchone()
        value = row["value"] if row else None
        try:
            value = int(value) if value is not None else None
        except (TypeError, ValueError):
            value = None
        if value is not None:
            PANEL_AUX_MESSAGE_IDS[key] = value
        return value
    except Exception:
        log.exception("Could not load auxiliary panel message")
        return None


def _save_panel_aux_message(chat_id, message_id):
    key = str(chat_id)
    if message_id is None:
        return
    PANEL_AUX_MESSAGE_IDS[key] = int(message_id)
    try:
        with connect() as db:
            db.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("panel_aux_message:" + key, str(message_id)),
            )
    except Exception:
        log.exception("Could not persist auxiliary panel message")


def _clear_panel_aux_message(chat_id):
    key = str(chat_id)
    PANEL_AUX_MESSAGE_IDS.pop(key, None)
    try:
        with connect() as db:
            db.execute("DELETE FROM settings WHERE key=?", ("panel_aux_message:" + key,))
    except Exception:
        log.exception("Could not clear auxiliary panel message")


def _load_panel_owner(chat_id):
    key = str(chat_id)
    if key in PANEL_MESSAGE_OWNERS:
        return PANEL_MESSAGE_OWNERS.get(key)
    try:
        with connect() as db:
            row = db.execute(
                "SELECT value FROM settings WHERE key=?",
                ("panel_owner:" + key,),
            ).fetchone()
        owner_id = row["value"] if row else None
        if owner_id:
            PANEL_MESSAGE_OWNERS[key] = str(owner_id)
        return str(owner_id) if owner_id else None
    except Exception:
        log.exception("Could not load panel controller")
        return None


def _save_panel_owner(chat_id, owner_id):
    key = str(chat_id)
    if owner_id is None:
        return
    PANEL_MESSAGE_OWNERS[key] = str(owner_id)
    try:
        with connect() as db:
            db.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("panel_owner:" + key, str(owner_id)),
            )
    except Exception:
        log.exception("Could not persist panel controller")


def _load_panel_state(chat_id):
    key = str(chat_id)
    if key in PANEL_MESSAGE_IDS:
        return PANEL_MESSAGE_IDS.get(key), PANEL_MESSAGE_SECTIONS.get(key)
    try:
        with connect() as db:
            rows = db.execute(
                "SELECT key,value FROM settings WHERE key IN (?,?)",
                ("panel_message:" + key, "panel_section:" + key),
            ).fetchall()
        values = {row["key"]: row["value"] for row in rows}
        message_id = values.get("panel_message:" + key)
        section = values.get("panel_section:" + key, "")
        if message_id:
            try:
                message_id = int(message_id)
            except (TypeError, ValueError):
                message_id = None
        if message_id is not None:
            PANEL_MESSAGE_IDS[key] = message_id
            PANEL_MESSAGE_SECTIONS[key] = section
        return message_id, section
    except Exception:
        log.exception("Could not load persisted panel state")
        return None, None


def _save_panel_state(chat_id, message_id, section):
    key = str(chat_id)
    PANEL_MESSAGE_IDS[key] = message_id
    PANEL_MESSAGE_SECTIONS[key] = section
    try:
        with connect() as db:
            db.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("panel_message:" + key, str(message_id)),
            )
            db.execute(
                "INSERT INTO settings(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                ("panel_section:" + key, str(section)),
            )
    except Exception:
        log.exception("Could not persist panel state")


def _clear_panel_state(chat_id):
    key = str(chat_id)
    PANEL_MESSAGE_IDS.pop(key, None)
    PANEL_MESSAGE_SECTIONS.pop(key, None)
    PANEL_MESSAGE_OWNERS.pop(key, None)
    PANEL_AUX_MESSAGE_IDS.pop(key, None)
    PANEL_HISTORY.pop(key, None)
    try:
        with connect() as db:
            db.execute(
                "DELETE FROM settings WHERE key IN (?,?,?,?,?)",
                ("panel_message:" + key, "panel_section:" + key, "panel_owner:" + key, "panel_aux_message:" + key, "panel_history:" + key),
            )
    except Exception:
        log.exception("Could not clear previous panel state")


def _panel_status_is_admin(member):
    member = member or {}
    status = member.get("status") or member.get("role") or ""
    if isinstance(status, dict):
        status = status.get("status") or status.get("name") or status.get("role") or ""
    return str(status).casefold().split(".")[-1] in ("creator", "owner", "administrator", "admin")


def _panel_group_subscription_active(chat_id):
    """Check an already-recorded group entitlement without starting a trial."""
    from datetime import datetime, timezone
    try:
        with connect() as db:
            row = db.execute(
                "SELECT access_until,trial_ends_at FROM groups WHERE chat_id=?",
                (str(chat_id),),
            ).fetchone()
        if not row:
            return False
        value = row["access_until"] or row["trial_ends_at"]
        if not value:
            return False
        end = datetime.fromisoformat(str(value))
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        return end > datetime.now(timezone.utc)
    except Exception:
        log.exception("Could not verify group panel subscription")
        return False


def _panel_request_allowed(bot, chat, sender):
    """Allow robot operators or confirmed admins of this group to open its panel.

    Subscription checks belong to paid actions, not to displaying the management
    dashboard. Individual moderation actions still enforce the bot permissions
    they need when executed.
    """
    uid = sender.get("id")
    if uid is None:
        return False
    username = str(sender.get("username") or sender.get("user_name") or "").lstrip("@").casefold()
    is_owner = bool(
        (OWNER_ID and str(uid) == str(OWNER_ID))
        or (OWNER_USERNAME and username == str(OWNER_USERNAME).lstrip("@").casefold())
    )
    if is_owner or is_bot_admin(uid):
        return True
    if chat.get("type") not in ("group", "supergroup") or chat.get("id") is None:
        return False
    try:
        return is_group_admin(bot, chat["id"], uid) is True
    except Exception:
        log.exception("Panel access verification failed closed")
        return False


def send_public_panel(bot, chat_id, controller_id=None, chat=None, sender=None):
    """Send a fresh panel message for every explicit panel request."""
    chat = chat or {"id": chat_id, "type": "private"}
    sender = sender or {"id": controller_id}
    role = _panel_role(bot, chat, sender)
    home_text = _panel_home_text(role or "public")
    home_keyboard = _panel_home_keyboard(bot, chat, sender)
    # Every explicit request sends a new message; never edit/reuse the old panel.
    result = bot.send_message(
        chat_id, home_text, parse_mode="HTML",
        reply_markup=home_keyboard,
    )
    message_id = None
    if isinstance(result, dict):
        message_id = result.get("message_id")
        if message_id is None and isinstance(result.get("message"), dict):
            message_id = result["message"].get("message_id")
    if message_id is None:
        log.error("Bale sendMessage returned no message_id; panel state was not saved")
        return
    _save_panel_state(chat_id, message_id, "home")
    _save_panel_owner(chat_id, controller_id)
    _save_panel_session(
        chat_id, message_id, section="home",
        controller_id=str(controller_id) if controller_id is not None else None,
        history=[],
    )
    _clear_panel_history(chat_id)
    _clear_panel_aux_message(chat_id)


def reject_non_controller_panel_callback(bot, callback):
    """Protect every interactive button attached to the active panel message."""
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    message_id = message.get("message_id")
    actor = callback.get("from") or callback.get("from_user") or callback.get("user") or {}
    uid = actor.get("id")
    if chat_id is None or message_id is None:
        return False
    session = _load_panel_session(chat_id, message_id)
    if not session:
        active_message_id, _ = _load_panel_state(chat_id)
        active_aux_id = _load_panel_aux_message(chat_id)
        is_legacy_active = (
            (active_message_id is not None and str(active_message_id) == str(message_id))
            or (active_aux_id is not None and str(active_aux_id) == str(message_id))
        )
        if not is_legacy_active:
            return False
        controller_id = _load_panel_owner(chat_id)
    else:
        controller_id = session.get("controller_id")
    if controller_id is not None and uid is not None and str(uid) == str(controller_id):
        return False
    callback_id = callback.get("id") or callback.get("callback_id") or callback.get("callback_query_id")
    if callback_id:
        try:
            bot.answer_callback(
                callback_id,
                "فقط کاربری که پنل را باز کرده اجازه استفاده از دکمه‌های آن را دارد.",
                show_alert=True,
            )
        except Exception:
            log.debug("Could not reject unauthorized panel interaction", exc_info=True)
    return True

def handle_panel_callback(bot, callback):
    """Navigate the panel by editing its existing message; never stack menu messages."""
    data = str(callback.get("data") or "")
    if not data.startswith("mg:"):
        return False

    actor = callback.get("from") or callback.get("from_user") or callback.get("user") or {}
    uid = actor.get("id")
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id") or uid
    message_id = message.get("message_id")
    sender_username = str(actor.get("username") or actor.get("user_name") or "").lstrip("@").casefold()
    is_owner = bool(
        (OWNER_ID and str(uid) == str(OWNER_ID))
        or (OWNER_USERNAME and sender_username == OWNER_USERNAME)
    )
    is_operator = is_owner or is_bot_admin(uid)

    callback_id = callback.get("id") or callback.get("callback_id") or callback.get("callback_query_id")
    session = _load_panel_session(chat_id, message_id) if message_id is not None else {}
    auxiliary_message_id = _load_panel_aux_message(chat_id)
    if not session and message_id is not None:
        legacy_message_id, legacy_section = _load_panel_state(chat_id)
        if legacy_message_id is not None and str(legacy_message_id) == str(message_id):
            session = {
                "section": legacy_section or "home",
                "controller_id": _load_panel_owner(chat_id),
                "history": _load_panel_history(chat_id),
            }
            _save_panel_session(chat_id, message_id, **session)
    is_auxiliary_panel_message = auxiliary_message_id is not None and str(auxiliary_message_id) == str(message_id)
    controller_id = session.get("controller_id") if session else None
    if (
        uid is None
        or message_id is None
        or (not session and not is_auxiliary_panel_message)
    ):
        if callback_id:
            try:
                bot.answer_callback(callback_id, "این پنل قدیمی یا نامعتبر است؛ دوباره فرمان «پنل» را بفرست.", show_alert=True)
            except Exception:
                pass
        return True

    if controller_id is None or str(uid) != str(controller_id):
        if callback_id:
            try:
                bot.answer_callback(callback_id, "فقط کاربری که این پنل را باز کرده اجازه کنترل آن را دارد.", show_alert=True)
            except Exception:
                pass
        return True

    # Public panel navigation is allowed for the person who opened that panel.
    # Group controls and operator/owner sections remain permission-gated below.
    stored_message_id = message_id
    stored_section = session.get("section", "home")
    history = list(session.get("history") or [])
    section = data.split(":", 1)[1]
    filter_action = None
    if section.startswith("toggle_filter:"):
        filter_action = ("toggle", section.split(":", 1)[1])
        section = "moderation"
    elif section.startswith("filters_all:"):
        filter_action = ("all", section.split(":", 1)[1])
        section = "moderation"

    # Back pops one page from this chat's persisted navigation history.
    if section == "back":
        section = history.pop() if history else "home"
        _save_panel_session(chat_id, message_id, history=history)
    elif section == "home":
        history = []
        _save_panel_session(chat_id, message_id, history=history)
    elif stored_section and stored_section != section:
        # Moving from a selected group to its list is parent navigation.
        if stored_section.startswith("pickgroup:") and section == "groups":
            if history:
                history.pop()
            _save_panel_session(chat_id, message_id, history=history)
        else:
            if not history or history[-1] != stored_section:
                history.append(stored_section)
            _save_panel_session(chat_id, message_id, history=history)

    privileged_group_sections = {
        "group", "group_dashboard", "group_vip", "group_tools",
        "moderation", "entry", "mafia_start",
    }
    owner_only_sections = {
        "owner_dashboard", "owner_users", "owner_admins", "owner_logs",
        "owner_settings", "owner_services", "owner_access", "owner_admin_help",
        "texts", "channel", "groups",
    }
    group_context = chat.get("type") in ("group", "supergroup")
    group_access_denied = (
        section in privileged_group_sections
        and (
            (group_context and not _panel_request_allowed(bot, chat, actor))
            or (not group_context and not is_operator)
        )
    )
    owner_access_denied = (
        (section == "owner" or section == "owner_stats") and not is_operator
    ) or (section in owner_only_sections and not is_owner)
    if group_access_denied or owner_access_denied:
        if callback_id:
            try:
                bot.answer_callback(callback_id, "برای این بخش دسترسی مدیریتی لازم است.", show_alert=True)
            except Exception:
                pass
        return True

    if callback_id:
        try:
            bot.answer_callback(callback_id)
        except Exception:
            log.debug("Could not acknowledge panel callback", exc_info=True)

    def show(body, keyboard=None, parse_mode=None):
        # All panel navigation happens in the original root message.
        # This avoids a second message, scrolling/jumping, and send/delete flicker.
        if section == "home":
            body = _panel_home_text(_panel_role(bot, chat, actor))
            keyboard = _panel_home_keyboard(bot, chat, actor)
            parse_mode = "HTML"

        kwargs = {"reply_markup": keyboard or PANEL_BACK_KEYBOARD}
        if parse_mode:
            kwargs["parse_mode"] = parse_mode

        if stored_message_id is None:
            log.error("Cannot render panel section without the stored root message id")
            return

        try:
            bot.edit_message_text(chat_id, stored_message_id, body, **kwargs)
            _save_panel_state(chat_id, stored_message_id, section)
            _save_panel_session(chat_id, stored_message_id, section=section, history=history)
            # Clean up a detail message left behind by an older bot version,
            # but only after the root panel has been successfully updated.
            if auxiliary_message_id is not None and str(auxiliary_message_id) != str(stored_message_id):
                try:
                    bot.delete_message(chat_id, auxiliary_message_id)
                except Exception:
                    log.debug("Could not remove legacy auxiliary panel page", exc_info=True)
                _clear_panel_aux_message(chat_id)
        except Exception:
            # Never send a replacement on an edit failure: doing so recreates
            # the exact visible jump/duplicate-message behavior being fixed.
            log.warning("Could not edit the existing root panel message", exc_info=True)


    if section == "groups":
        with connect() as db:
            rows = db.execute(
                "SELECT chat_id,title FROM groups ORDER BY title COLLATE NOCASE LIMIT 30"
            ).fetchall()
        if not rows:
            show(
                "📂 هنوز گروهی در فهرست ثبت‌شده ربات وجود ندارد.\n"
                "پس از حضور ربات در گروه و دریافت نخستین پیام، گروه به‌صورت خودکار ثبت می‌شود.",
                PANEL_BACK_KEYBOARD,
            )
        else:
            rows_keyboard = [
                [{"text": "👥 " + (str(row["title"] or "گروه بدون نام")[:35]),
                  "callback_data": "mg:pickgroup:" + str(row["chat_id"])}]
                for row in rows
            ]
            rows_keyboard.append([{"text": "↩️ بازگشت به صفحه قبل", "callback_data": "mg:back"}])
            show(
                "📂 <b>فهرست گروه‌های ثبت‌شده</b>\n"
                "یک گروه را برای مشاهده جزئیات انتخاب کن.",
                {"inline_keyboard": rows_keyboard}, "HTML",
            )
        return True
    if section.startswith("pickgroup:"):
        selected_id = section.split(":", 1)[1]
        with connect() as db:
            row = db.execute(
                "SELECT chat_id,title,owner_id,trial_ends_at,access_until FROM groups WHERE chat_id=?",
                (selected_id,),
            ).fetchone()
        if not row:
            show("این گروه دیگر در فهرست ثبت‌شده وجود ندارد.", {
                "inline_keyboard": [[{"text": "🔄 تازه‌سازی فهرست", "callback_data": "mg:groups"}],
                                    [{"text": "↩️ بازگشت", "callback_data": "mg:back"}]]
            })
        else:
            title = html.escape(str(row["title"] or "گروه بدون نام"))
            show(
                f"<b>گروه انتخاب‌شده</b>\n👥 {title}\nشناسه: <code>{html.escape(str(row['chat_id']))}</code>\n\n"
                "برای اجرای فرمان‌های مدیریتی، وارد همین گروه شو و فرمان موردنظر را آنجا بفرست. "
                "ربات باید در گروه حضور داشته باشد و مجوز لازم را داشته باشد.",
                {"inline_keyboard": [
                    [{"text": "📂 بازگشت به فهرست گروه‌ها", "callback_data": "mg:groups"}],
                    [{"text": "↩️ بازگشت", "callback_data": "mg:back"}],
                ]}, "HTML",
            )
        return True
    if section == "home":
        show(PUBLIC_PANEL_TEXT, PANEL_INLINE_KEYBOARD, "HTML")
    elif section == "texts":
        if not is_owner:
            show("⛔ مدیریت متن‌های اصلی فقط برای مالک ربات فعال است.")
        else:
            show(
                "<b>📝 مرکز مدیریت متن‌های ربات</b>\n━━━━━━━━━━━━━━━━━━\n"
                "متن استارت: <code>تنظیم متن استارت متن دلخواه</code> | <code>پیش‌نمایش استارت</code> | <code>استارت پیش‌فرض</code>\n"
                "متن راهنما: <code>تنظیم متن راهنما متن دلخواه</code> | <code>پیش‌نمایش راهنما</code> | <code>راهنما پیش‌فرض</code>\n"
                "متغیرهای استارت و راهنما: <code>{name}</code>، <code>{username}</code>، <code>{id}</code>، "
                "<code>{date}</code>، <code>{time}</code>، <code>{weekday}</code>، <code>{week}</code>، <code>{access}</code>.\n\n"
                "متن خوشامد و خداحافظی برای هر گروه جداگانه از پنل ابزار اعضای همان گروه مدیریت می‌شود.",
                PANEL_BACK_KEYBOARD, "HTML",
            )
    elif section == "assistant":
        show(
            "پاسخ‌گوی داخلی MASIH GUARD\n━━━━━━━━━━━━━━━━━━\n"
            "این بخش از موتور پاسخ‌گوی خود ربات استفاده می‌کند و برای گفت‌وگوی پایه به کلید هوش مصنوعی نیاز ندارد.\n"
            "در گفت‌وگوی خصوصی هر پیام متنی را بفرست؛ در گروه با «ربات ...»، @Masihgardbot یا ریپلای به پیام ربات صدایش کن.\n"
            "فرمان‌ها، راهنمای ربات، قابلیت‌های ثبت‌شده و پرسش‌های متداول پاسخ داده می‌شوند.\n"
            "دستیار هوش مصنوعی عمومی هنوز فعال نشده است و این بخش ادعای فعال‌بودن آن را ندارد."
        )
    elif section == "moderation":
        if chat.get("type") not in ("group", "supergroup"):
            show("🔐 تنظیم محافظ‌ها فقط از پنل بازشده داخل همان گروه انجام می‌شود.")
        else:
            from moderation_rules import RULES, enabled_flags
            settings = get_group_settings(chat_id)
            flags = enabled_flags(settings)
            if filter_action:
                action, key = filter_action
                if action == "toggle" and key in RULES:
                    flags[key] = not flags.get(key, True)
                elif action == "all" and key in ("on", "off"):
                    flags = {name: key == "on" for name in RULES}
                else:
                    show("درخواست تغییر فیلتر معتبر نیست.")
                    return True
                settings["moderation_filters"] = dict(flags)
                set_group_settings(chat_id, settings)
                log_action(uid, "panel_moderation_toggle", f"{chat_id}:{action}:{key}")
            rows = []
            for key, meta in RULES.items():
                state = flags.get(key, True)
                rows.append([{
                    "text": ("🟢 " if state else "⚪ ") + meta["label"],
                    "callback_data": "mg:toggle_filter:" + key,
                }])
            rows.extend([
                [{"text": "✅ روشن‌کردن همه محافظ‌ها", "callback_data": "mg:filters_all:on"}],
                [{"text": "⏸ خاموش‌کردن همه محافظ‌ها", "callback_data": "mg:filters_all:off"}],
                [{"text": "↩️ بازگشت", "callback_data": "mg:back"}],
            ])
            show(
                "<b>🛡️ محافظ محتوای گروه | تنظیم زنده</b>\n"
                "روی هر گزینه بزن تا همان فیلتر روشن/خاموش شود.\n"
                "🟢 فعال | ⚪ خاموش\n"
                "تغییرات برای همین گروه ذخیره می‌شوند.",
                {"inline_keyboard": rows},
                "HTML",
            )
    elif section == "mafia":
        show(
            "مرکز بازی مافیا\n━━━━━━━━━━━━━━━━━━\n"
            "ظرفیت‌های ۶، ۸ و ۱۰ نفره، نقش خصوصی، شب، روز و رأی‌گیری.\n"
            "بازیکنان برای دریافت نقش خصوصی باید قبلاً پیوی ربات را با /start فعال کرده باشند.\n"
            "این بازی صرفاً نقش‌آفرینی و رأی‌گیری دوستانه است؛ بدون شرط‌بندی و گروگذاری.",
            {"inline_keyboard": [
                [{"text": "🎭 ساخت اتاق مافیا در همین گروه", "callback_data": "mg:mafia_start"}],
                [{"text": "↩️ بازگشت", "callback_data": "mg:back"}],
            ]},
            "HTML",
        )
    elif section == "mafia_start":
        if chat.get("type") not in ("group", "supergroup"):
            show("برای ساخت اتاق مافیا، پنل را از داخل گروه باز کن.")
        else:
            synthetic = {"chat": chat, "from": actor, "text": "/mafia"}
            if not handle_mafia_message(bot, synthetic):
                show("ساخت اتاق مافیا انجام نشد؛ دسترسی مدیر گروه و وضعیت بازی را بررسی کن.")
    elif section == "commands":
        show(HELP, PANEL_BACK_KEYBOARD, "HTML")
    elif section == "account":
        active, until = access_status(uid)
        until_text = until.astimezone(TIMEZONE).strftime("%Y/%m/%d %H:%M") if until else "ثبت نشده"
        body = (
            f"<b>حساب کاربری</b>\nوضعیت: <b>{'فعال' if active else 'غیرفعال/پایان‌یافته'}</b>"
            f"\nاعتبار تا: <b>{until_text}</b>\nشناسه: <code>{html.escape(str(uid))}</code>"
        )
        show(body, PANEL_BACK_KEYBOARD, "HTML")
    elif section == "games":
        from games import games_menu, games_keyboard
        rows = games_keyboard()[:-1] + extended_games_keyboard()[:-1]
        rows.append([{"text": "💣 میدان مین | بازی فکری", "callback_data": "ms:new"}])
        rows.append([{"text": "🎮 ۱۰ بازی آرکید بدون شرط‌بندی", "callback_data": "mg:free_arcade"}])
        rows += PANEL_BACK_KEYBOARD["inline_keyboard"]
        show(games_menu() + "\n\n" + extended_games_menu() + "\n\n" + free_arcade_menu_text() + "\n\n💣 میدان مین: بازی مهارتی بدون شرط‌بندی و کسر امتیاز.", {"inline_keyboard": rows}, "HTML")
    elif section == "advanced_games":
        show(extended_games_menu(), {"inline_keyboard": extended_games_keyboard()}, "HTML")
    elif section == "free_arcade":
        show(free_arcade_menu_text(), {"inline_keyboard": free_arcade_keyboard()}, "HTML")
    elif section == "fonts":
        show(
            "مرکز ۲۰۰ سبک نوشتاری\n━━━━━━━━━━━━━━━━━━\n"
            "برای دریافت سبک‌ها، پیام بعدی را به این شکل بفرست:\n"
            "«فونت مسیح هکرینگ»\n"
            "برای متن دلخواه: «فونت متن شما»"
        )
    elif section == "media":
        media_keyboard = {"inline_keyboard": [
            [{"text": "▶️ پخش / ادامه صف", "callback_data": "md:play"},
             {"text": "⏭ پخش مورد بعدی", "callback_data": "md:next"}],
            [{"text": "📃 نمایش فهرست صف", "callback_data": "md:list"},
             {"text": "⏹ توقف صف", "callback_data": "md:stop"}],
            [{"text": "↩️ بازگشت به صفحه قبل", "callback_data": "mg:back"}],
        ]}
        show(
            "مرکز رسانه گروه\n━━━━━━━━━━━━━━━━━━\n"
            "ابتدا فایل صوتی یا ویدئوی مجاز را در همین گروه ارسال کن تا وارد صف شود.\n"
            "از دکمه‌های زیر برای مدیریت صف استفاده کن.\n"
            "توقف فقط فایل‌های منتظر را متوقف می‌کند؛ فایل ارسال‌شده قابل مکث یا جست‌وجوی زمانی نیست.",
            media_keyboard,
        )
    elif section == "entry":
        show(
            "محافظ ورود گروه\n━━━━━━━━━━━━━━━━━━\n"
            "«تنظیم جوین @نام‌کانال» — اجبار عضویت در کانال\n"
            "«لغو جوین» و «وضعیت جوین» — کنترل جوین اجباری\n"
            "«تنظیم دعوت ۱» تا «تنظیم دعوت ۳» — شرط دعوت محدود\n"
            "«لغو دعوت»، «وضعیت دعوت» و «وضعیت محافظ» — مشاهده و کنترل وضعیت\n"
            "این تنظیمات فقط برای مدیر همان گروه است و به‌صورت پیش‌فرض خاموش‌اند."
        )
    elif section == "channel":
        if not is_owner:
            show("مدیریت کانال فقط در اختیار مالک اصلی ربات است.")
        else:
            body = (
                "<b>مدیریت کانال بله</b>\n"
                "<code>/channel_info @channel</code> — اطلاعات کانال\n"
                "<code>/channel_post @channel | متن</code> — انتشار پست\n"
                "<code>/channel_delete @channel MESSAGE_ID</code> — حذف پست\n"
                "<code>/channel_pin @channel MESSAGE_ID</code> — سنجاق پست\n"
                "<code>/channel_unpin @channel [MESSAGE_ID]</code> — برداشتن سنجاق\n"
                "ربات باید مدیر کانال و دارای مجوزهای مربوط باشد."
            )
            show(body, PANEL_BACK_KEYBOARD, "HTML")
    elif section == "group_dashboard":
        if chat.get("type") not in ("group", "supergroup"):
            show("🔐 داشبورد فقط از پنل بازشده داخل همان گروه قابل مشاهده است.")
        else:
            show(
                _group_dashboard_text(bot, chat),
                {"inline_keyboard": [
                    [{"text": "🔞 تنظیم محافظ‌ها", "callback_data": "mg:moderation"}],
                    [{"text": "🚪 تنظیم محافظ ورود", "callback_data": "mg:entry"}],
                    [{"text": "👥 خوشامد، آمار و اعضا", "callback_data": "mg:group_tools"}],
                    [{"text": "👑 وضعیت VIP گروه", "callback_data": "mg:group_vip"}],
                    [{"text": "↩️ بازگشت", "callback_data": "mg:back"}],
                ]},
                "HTML",
            )
    elif section == "group_vip":
        if chat.get("type") not in ("group", "supergroup"):
            show("🔐 وضعیت VIP گروه را از پنل همان گروه مشاهده کن.")
        else:
            show(
                _group_vip_text(chat_id),
                {"inline_keyboard": [
                    [{"text": "🎧 درخواست فعال‌سازی / تمدید VIP", "url": SELLER_PROFILE}],
                    [{"text": "📊 داشبورد گروه", "callback_data": "mg:group_dashboard"}],
                    [{"text": "↩️ بازگشت", "callback_data": "mg:back"}],
                ]},
                "HTML",
            )
    elif section == "group_tools":
        if chat.get("type") not in ("group", "supergroup"):
            show("🔐 ابزار اعضا و آمار باید از پنل بازشده داخل همان گروه استفاده شود.")
        else:
            from group_tools_service import _keyboard as group_tools_keyboard
            show(
                "<b>👥 ابزار اعضا، خوشامد و گزارش گروه</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "دکمه‌ها مستقیماً تنظیمات و ابزارهای واقعی همین گروه را اجرا می‌کنند.\n"
                "تگ اعضا فقط از فهرست اعضایی انجام می‌شود که ربات قبلاً مشاهده کرده است.",
                {"inline_keyboard": group_tools_keyboard() + PANEL_BACK_KEYBOARD["inline_keyboard"]},
                "HTML",
            )
    elif section == "group":
        body = (
            "<b>🛡️ مرکز مدیریت گروه</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<b>محافظت و کنترل اعضا</b>\n"
            "• قفل لینک، تبلیغات، توهین و محتوای نامناسب از بخش محافظ محتوای گروه\n"
            "• سکوت، رفع سکوت، بن و اخراج با ریپلای روی پیام عضو\n"
            "• پین و برداشتن پین پیام با ریپلای\n"
            "\n<b>ابزارهای تکمیلی اعضا</b>\n"
            "• خوشامدگویی و خداحافظی خودکار با منشن عضو، نام گروه و ساعت ورود\n"
            "• متن اختصاصی هر گروه با «تنظیم خوشامد متن دلخواه»؛ متغیرها: {name}، {group}، {time} و {date}\n"
            "• آمار فعالیت ثبت‌شده گروه\n"
            "• تگ اعضای فعال، اعضای ثبت‌شده، مدیران، مالک، عادی و تازه‌واردها\n"
            "\n<b>فرمان‌های داخل گروه</b>\n"
            "• <code>پنل گروه</code> — بازکردن ابزارهای تکمیلی همین بخش\n"
            "• <code>آمار گروه</code> — مشاهده آمار\n"
            "• روی پیام ریپلای کن: <code>سکوت ۱۰</code>، <code>رفع سکوت</code>، <code>بن</code>، <code>اخراج</code>، <code>پین</code>\n"
            "\nاین قسمت فقط یکی از بخش‌های پنل اصلی است؛ سایر بخش‌های پنل در جای خود باقی هستند. "
            "تمام عملیات مدیریتی فقط برای مدیران و مالک همان گروه و با مجوزهای لازم ربات اجرا می‌شود."
        )
        show(body, PANEL_BACK_KEYBOARD, "HTML")
    elif section == "free":
        show(free_panel_text(), PANEL_BACK_KEYBOARD, "HTML")
    elif section == "vip_catalog":
        show(vip_page_text(0), vip_page_keyboard(0), "HTML")
    elif section.startswith("vip_page:"):
        try:
            page = int(section.split(":", 1)[1])
        except (TypeError, ValueError):
            page = 0
        page = max(0, min(19, page))
        show(vip_page_text(page), vip_page_keyboard(page), "HTML")
    elif section in ("diamonds", "vip", "market"):
        show(panel_content(section, uid), PANEL_BACK_KEYBOARD, "HTML")
    elif section == "support":
        body, keyboard = support_panel()
        show(body, keyboard, "HTML")
    elif section == "tools":
        body = (
            "<b>ابزارهای کاربردی</b>\n"
            "• «فونت متن دلخواه» — ۲۰۰ سبک نوشتاری\n"
            "• «فال» — کارت تصویری سرگرمی\n"
            "• <code>/calendar</code> — تاریخ چندگانه\n"
            "• <code>/ping</code> — بررسی پاسخ‌گویی\n"
            "• «هوش [پرسش]» — دستیار؛ پاسخ عمومی به AI_API_KEY نیاز دارد."
        )
        show(body, PANEL_BACK_KEYBOARD, "HTML")
    elif section == "fortune":
        active, _ = access_status(uid)
        if not active:
            show("برای دریافت فال تصویری ابتدا /start را در گفت‌وگوی خصوصی ربات اجرا کن یا اشتراک را تمدید کن.")
        else:
            card_path = None
            try:
                card_path, title, _fortune_text = create_fortune_card()
                bot.send_photo(
                    chat_id,
                    card_path,
                    caption=f"🔮 <b>فال تصویری شما | {html.escape(title)}</b>\n『 Masih Hackring 』\n<i>صرفاً برای سرگرمی و الهام</i>",
                    parse_mode="HTML",
                )
                # Also send the full reading as selectable, high-contrast text so it
                # remains readable on small screens even if the image is compressed.
                if _fortune_text:
                    bot.send_message(
                        chat_id,
                        "🔮 <b>متن کامل فال</b>\n━━━━━━━━━━━━━━━━━━\n" + html.escape(str(_fortune_text)),
                        parse_mode="HTML",
                    )
                show("✅ تصویر فال و متن خوانای کامل آن ارسال شد.", PANEL_BACK_KEYBOARD)
            except Exception:
                log.exception("Panel fortune image action failed")
                show("⚠️ ساخت یا ارسال کارت فال انجام نشد. کمی بعد دوباره امتحان کن.")
            finally:
                if card_path:
                    try:
                        os.remove(card_path)
                    except OSError:
                        pass
    elif section == "calendar":
        show(format_today())
    elif section == "help":
        show(HELP, PANEL_BACK_KEYBOARD, "HTML")
    elif section == "owner":
        if not is_operator:
            show("این بخش فقط برای مالک و مدیران مجاز است.")
        else:
            with connect() as db:
                users_count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                groups_count = db.execute("SELECT COUNT(*) FROM groups").fetchone()[0]
                admins_count = db.execute("SELECT COUNT(*) FROM bot_admins").fetchone()[0]
            body = (
                f"<b>پنل مدیریت</b>\nکاربران ثبت‌شده: <b>{users_count}</b>"
                f"\nگروه‌های ثبت‌شده: <b>{groups_count}</b>\nمدیران ربات: <b>{admins_count}</b>"
                "\n\n<code>/admins</code> — فهرست مدیران"
                "\n<code>/addadmin USER_ID</code> — افزودن مدیر"
                "\n<code>/removeadmin USER_ID</code> — حذف مدیر"
                "\n<code>/grant USER_ID DAYS</code> — تمدید کاربر"
                "\n<code>/grant_group GROUP_ID DAYS</code> — تمدید گروه"
            )
            owner_keys = {"inline_keyboard": [
                [{"text": "فهرست مدیران", "callback_data": "mg:owner_admins"}],
                [{"text": "آمار کاربران و گروه‌ها", "callback_data": "mg:owner_stats"}],
                [{"text": "راهنمای افزودن و حذف مدیر", "callback_data": "mg:owner_admin_help"}],
                [{"text": "مدیریت اشتراک کاربران و گروه‌ها", "callback_data": "mg:owner_access"}],
                [{"text": "بازگشت به صفحه قبل", "callback_data": "mg:back"}],
            ]}
            show(body, owner_keys, "HTML")
    elif section == "owner_dashboard":
        if not is_owner:
            show("این بخش فقط برای مالک اصلی است.")
        else:
            with connect() as db:
                users_count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                groups_count = db.execute("SELECT COUNT(*) FROM groups").fetchone()[0]
                admins_count = db.execute("SELECT COUNT(*) FROM bot_admins").fetchone()[0]
                logs_count = db.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
                active_users = db.execute("SELECT COUNT(*) FROM users WHERE blocked=0").fetchone()[0]
            body = (
                "<b>📊 داشبورد فرماندهی MASIH GUARD</b>\\n━━━━━━━━━━━━━━━━━━\\n"
                f"👤 کاربران ثبت‌شده: <b>{users_count}</b>\\n"
                f"🟢 حساب‌های مسدودنشده: <b>{active_users}</b>\\n"
                f"👥 گروه‌های ثبت‌شده: <b>{groups_count}</b>\\n"
                f"🛡️ مدیران ربات: <b>{admins_count}</b>\\n"
                f"📜 رویدادهای ثبت‌شده: <b>{logs_count}</b>"
            )
            show(body, {"inline_keyboard": [
                [{"text": "📂 گروه‌ها", "callback_data": "mg:groups"}, {"text": "👥 کاربران", "callback_data": "mg:owner_users"}],
                [{"text": "📜 گزارش عملیات", "callback_data": "mg:owner_logs"}],
                [{"text": "🩺 سلامت سرویس", "callback_data": "mg:owner_services"}],
                [{"text": "🏠 صفحه اصلی", "callback_data": "mg:home"}],
            ]}, "HTML")
    elif section == "owner_users":
        if not is_owner:
            show("این بخش فقط برای مالک اصلی است.")
        else:
            with connect() as db:
                rows = db.execute(
                    "SELECT user_id,username,first_name,blocked,created_at FROM users ORDER BY created_at DESC LIMIT 20"
                ).fetchall()
                total = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            body = ["<b>👥 آخرین کاربران ثبت‌شده</b>", f"تعداد کل: {total}", "━━━━━━━━━━━━━━━━━━"]
            for row in rows:
                name = html.escape(str(row["first_name"] or row["username"] or "بدون نام"))
                username = (" @" + html.escape(str(row["username"])) if row["username"] else "")
                state = "⛔ مسدود" if row["blocked"] else "🟢 عادی"
                body.append(f"• {name}{username} | <code>{html.escape(str(row['user_id']))}</code> | {state}")
            if not rows:
                body.append("هنوز کاربری ثبت نشده است.")
            body.append("\\nبرای جست‌وجوی دقیق یا تغییر وضعیت، از فرمان‌های مدیریتی موجود استفاده کن؛ این صفحه فقط فهرست واقعی دیتابیس را نشان می‌دهد.")
            show("\\n".join(body), {"inline_keyboard": [
                [{"text": "🔄 تازه‌سازی", "callback_data": "mg:owner_users"}],
                [{"text": "🏠 صفحه اصلی", "callback_data": "mg:home"}],
            ]}, "HTML")
    elif section == "owner_logs":
        if not is_owner:
            show("این بخش فقط برای مالک اصلی است.")
        else:
            with connect() as db:
                rows = db.execute(
                    "SELECT actor_id,action,detail,created_at FROM audit_logs ORDER BY id DESC LIMIT 15"
                ).fetchall()
            body = ["<b>📜 آخرین گزارش عملیات</b>", "━━━━━━━━━━━━━━━━━━"]
            for row in rows:
                detail = html.escape(str(row["detail"] or "")[:140])
                body.append(
                    f"• <b>{html.escape(str(row['action']))}</b> | "
                    f"مدیر: <code>{html.escape(str(row['actor_id']))}</code>\\n"
                    f"<i>{html.escape(str(row['created_at']))}</i>\\n{detail}"
                )
            if not rows:
                body.append("هنوز رویدادی در گزارش عملیات ثبت نشده است.")
            show("\\n\\n".join(body), {"inline_keyboard": [
                [{"text": "🔄 تازه‌سازی گزارش", "callback_data": "mg:owner_logs"}],
                [{"text": "🏠 صفحه اصلی", "callback_data": "mg:home"}],
            ]}, "HTML")
    elif section == "owner_settings":
        if not is_owner:
            show("این بخش فقط برای مالک اصلی است.")
        else:
            with connect() as db:
                rows = db.execute("SELECT key,value FROM settings ORDER BY key LIMIT 40").fetchall()
            body = ["<b>⚙️ تنظیمات پایدار ذخیره‌شده</b>", "━━━━━━━━━━━━━━━━━━"]
            for row in rows:
                key = str(row["key"])
                # Never reveal credentials or secret-like setting values in the owner panel.
                if any(word in key.casefold() for word in ("token", "secret", "password", "api_key")):
                    value = "•••••• (محرمانه)"
                else:
                    value = html.escape(str(row["value"])[:100])
                body.append(f"• <code>{html.escape(key)}</code>: {value}")
            if not rows:
                body.append("تنظیم ذخیره‌شده‌ای در جدول تنظیمات وجود ندارد.")
            body.append("\\nاین صفحه فقط وضعیت ذخیره‌سازی را نمایش می‌دهد؛ تغییرات حساس از اینجا بدون فرم تأیید اجرا نمی‌شوند.")
            show("\\n".join(body), {"inline_keyboard": [
                [{"text": "🔄 تازه‌سازی", "callback_data": "mg:owner_settings"}],
                [{"text": "🏠 صفحه اصلی", "callback_data": "mg:home"}],
            ]}, "HTML")
    elif section == "owner_services":
        if not is_owner:
            show("این بخش فقط برای مالک اصلی است.")
        else:
            age = max(0, int(time.monotonic() - HEALTH_STATE["last_poll"]))
            error = html.escape(str(HEALTH_STATE.get("last_error") or "ثبت نشده")[:300])
            body = (
                "<b>🩺 سلامت سرویس MASIH GUARD</b>\\n━━━━━━━━━━━━━━━━━━\\n"
                f"وضعیت پردازش: <b>{'فعال' if age < 180 else 'بدون دریافت به‌روزرسانی اخیر'}</b>\\n"
                f"آخرین Poll: <b>{age} ثانیه قبل</b>\\n"
                f"تعداد به‌روزرسانی‌ها: <b>{HEALTH_STATE['updates']}</b>\\n"
                f"آخرین خطای ثبت‌شده: <code>{error}</code>\\n\\n"
                "وضعیت زنده فقط مربوط به همین نمونه اجرایی است؛ خطاهای کامل اجرا در گزارش لاگ میزبان دیده می‌شوند."
            )
            show(body, {"inline_keyboard": [
                [{"text": "🔄 بررسی دوباره", "callback_data": "mg:owner_services"}],
                [{"text": "📜 گزارش عملیات", "callback_data": "mg:owner_logs"}],
                [{"text": "🏠 صفحه اصلی", "callback_data": "mg:home"}],
            ]}, "HTML")
    elif section == "owner_admins":
        if not is_owner:
            show("این عملیات فقط در اختیار مالک اصلی است.")
        else:
            rows = list_bot_admins()
            lines = ["فهرست مدیران ربات", "━━━━━━━━━━━━━━━━━━"]
            lines.extend(f"{i}. {html.escape(str(row['user_id']))}" for i, row in enumerate(rows, 1))
            if not rows:
                lines.append("هنوز مدیر فرعی ثبت نشده است.")
            show("\n".join(lines))
    elif section == "owner_stats":
        if not is_operator:
            show("این بخش فقط برای مالک و مدیران مجاز است.")
        else:
            with connect() as db:
                users_count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                groups_count = db.execute("SELECT COUNT(*) FROM groups").fetchone()[0]
                admins_count = db.execute("SELECT COUNT(*) FROM bot_admins").fetchone()[0]
            show(f"آمار سامانه\nکاربران: {users_count}\nگروه‌ها: {groups_count}\nمدیران: {admins_count}")
    elif section == "owner_access":
        if not is_owner:
            show("این بخش فقط برای مالک اصلی است.")
        else:
            show(
                "مدیریت اعتبار و اشتراک\n━━━━━━━━━━━━━━━━━━\n"
                "تمدید اعتبار کاربر: «تمدید کاربر USER_ID DAYS»\n"
                "تمدید اعتبار گروه: «تمدید گروه GROUP_ID DAYS»\n"
                "فعال‌سازی از داخل همان گروه: «فعال‌سازی ۳۰» یا هر تعداد روز مثبت؛ فقط مالک اصلی\n"
                "نمونه: تمدید کاربر 123456 30\n"
                "برای تمدید گروه، گروه باید قبلاً در دیتابیس ربات ثبت شده باشد."
            )
    elif section == "owner_admin_help":
        if not is_owner:
            show("این بخش فقط برای مالک اصلی است.")
        else:
            show(
                "مدیریت مدیران ربات\n"
                "افزودن مدیر با شناسه: /addadmin USER_ID یا «افزودن مدیر USER_ID»\n"
                "حذف مدیر با شناسه: /removeadmin USER_ID یا «حذف مدیر USER_ID»\n"
                "همچنین می‌توانی روی پیام کاربر ریپلای کنی و «افزودن مدیر» یا «حذف مدیر» بفرستی.\n"
                "فهرست مدیران: «فهرست مدیران»\n"
                "فقط مالک اصلی مجاز به تغییر فهرست مدیران است."
            )
    return True

def send_calendar(bot, chat_id):
    caption = format_today()
    try:
        bot.send_photo(chat_id, observance_image_url(), caption=caption, parse_mode="HTML")
    except Exception as exc:
        log.warning("Calendar image could not be sent: %s", exc)
        bot.send_message(chat_id, caption, parse_mode="HTML")


def ask_ai(question):
    offline = local_answer(question)
    if offline:
        return "🧠 <b>دستیار MASIH GUARD</b>\n━━━━━━━━━━━━━━━━━━\n" + offline
    if not AI_API_KEY:
        greeting = normalize(question)
        if any(word in greeting for word in ("سلام", "درود", "خوبی", "چه خبر")):
            return "سلام! من دستیار داخلی MASIH GUARD هستم. درباره فرمان‌ها، مدیریت گروه، بازی‌ها، فونت‌ها، تقویم، فال و تنظیمات ربات سؤال بپرس."
        if any(word in greeting for word in ("ممنون", "مرسی", "سپاس", "تشکر")):
            return "خواهش می‌کنم. هر زمان درباره امکانات و فرمان‌های همین ربات پرسشی داشتی، بپرس."
        if any(word in greeting for word in ("قابلیت", "امکانات", "چه کار", "چه کاری")):
            return local_answer("قابلیت‌های ربات") or "امکانات اصلی در پنل ربات دسته‌بندی شده‌اند."
        return (
            "پرسشت را دریافت کردم. من بدون کلید سرویس هوش مصنوعی فقط می‌توانم از دانش داخلی ربات پاسخ دقیق بدهم؛ "
            "برای راهنمایی بهتر، سؤال را مشخص‌تر بپرس یا از بخش «راهنمای کامل» پنل استفاده کن. "
            "برای پاسخ آزاد به موضوعات عمومی، مالک باید AI_API_KEY را در تنظیمات هاست وارد کند."
        )
    prompt = (
        "تو دستیار رسمی فارسی MASIH GUARD BALE هستی. "
        "با فارسی روان، حرفه‌ای، دقیق و خلاصه پاسخ بده. "
        "نام سازنده دقیقاً 『 Masih Hackring 』، نام فارسی مسیح هکرینگ و شناسه @masih_Hack است. "
        "اطلاعات زیر مرجع اصلی تو درباره قابلیت‌ها و فرمان‌هاست؛ چیزی اختراع نکن. "
        "اگر کاربر درباره سایت و خدماتش پرسید و URL یا API ارائه نشده، لینک یا خدمت نساز و آدرس دقیق را بخواه. "
        "اگر درخواست اجرای یک فرمان واقعی مثل شروع مافیا مطرح شد، توضیح بده که اجرای آن توسط کد ربات و بررسی دسترسی انجام می‌شود؛ ادعای اجرای موفق نکن. "
        "درخواست‌های خطرناک یا غیرقانونی را راهنمایی عملی نکن.\n\n"
        + knowledge_text()
    )
    try:
        response = requests.post(
            f"{AI_BASE_URL}/chat/completions",
            headers={
                "Authorization": f"Bearer {AI_API_KEY}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://github.com/masihollah00/MASIH-GUARD-BALE",
                "X-Title": "MASIH GUARD BALE",
            },
            json={
                "model": AI_MODEL,
                "messages": [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": question[:5000]},
                ],
                "temperature": 0.6,
                "max_tokens": 900,
            },
            timeout=35,
        )
        response.raise_for_status()
        data = response.json()
        answer = data["choices"][0]["message"]["content"].strip()
        if not answer:
            raise ValueError("Empty AI response")
        return "🧠 <b>دستیار هوشمند MASIH GUARD</b>\n━━━━━━━━━━━━━━━━━━\n" + answer[:3800]
    except Exception:
        log.exception("AI assistant request failed")
        return "⚠️ دستیار در حال حاضر نتوانست پاسخ بگیرد. کمی بعد دوباره امتحان کنید."


def handle_message(bot, message):
    chat = message.get("chat") or {}
    sender = message.get("from") or message.get("from_user") or {}
    chat_id = chat.get("id")
    uid = sender.get("id")
    if chat_id is None or uid is None:
        return

    # Mini-app payloads are untrusted. Only explicit, allowlisted actions are accepted.
    web_app_data = message.get("web_app_data") or {}
    if web_app_data:
        try:
            raw_payload = web_app_data.get("data")
            if not isinstance(raw_payload, str) or len(raw_payload.encode("utf-8")) > 4096:
                raise ValueError("invalid mini-app payload")
            payload = json.loads(raw_payload)
            if not isinstance(payload, dict):
                raise ValueError("invalid mini-app action")
            action = payload.get("action")
            if action == "ask_assistant":
                question = payload.get("question")
                if not isinstance(question, str) or not question.strip() or len(question) > 1500:
                    raise ValueError("invalid assistant question")
                answer = ask_ai(question.strip()) if AI_API_KEY else reply_for_text(question.strip(), owner=False)
                bot.send_message(chat_id, answer, parse_mode="HTML")
                log_action(uid, "miniapp_assistant_question", question[:120])
                return
            if action == "launch_game":
                if chat.get("type") not in ("group", "supergroup"):
                    bot.send_message(chat_id, "🎮 برای اجرای بازی، مینی‌اپ را از دکمه‌ای که داخل گروه ارسال می‌شود باز کن.")
                    return
                engine, game_command, game = parse_game_launch(raw_payload)
                synthetic = dict(message)
                synthetic["text"] = game_command
                if engine == "basic":
                    handle_games_message(bot, synthetic)
                elif engine == "mines":
                    from minesweeper_game import start_game as start_minesweeper_game
                    start_minesweeper_game(bot, synthetic)
                elif engine == "arcade":
                    launch_free_arcade_game(bot, synthetic, game)
                elif engine == "mafia":
                    # The Mafia engine enforces group-admin permissions, private
                    # role delivery, room capacity and phase transitions itself.
                    handle_mafia_message(bot, synthetic)
                else:
                    from extended_games import start_game as start_extended_game
                    start_extended_game(bot, synthetic)
                log_action(uid, "miniapp_launch_game", game)
                return
            raise ValueError("unsupported mini-app action")
        except Exception:
            log.exception("Mini-app action failed")
            bot.send_message(chat_id, "⚠️ درخواست مینی‌اپ انجام نشد. صفحه را دوباره باز کن و مجدداً تلاش کن.")
        return

    text = (message.get("text") or "").strip()
    lowered = normalize(text)
    sender_username = str(sender.get("username") or sender.get("user_name") or "").lstrip("@").casefold()
    is_owner = bool((OWNER_ID and str(uid) == str(OWNER_ID)) or (OWNER_USERNAME and sender_username == OWNER_USERNAME))
    from command_aliases import translate_persian_command, persian_help_text
    text = translate_persian_command(text)
    message["text"] = text
    lowered = normalize(text)
    upsert_user(uid, sender.get("username", ""), sender.get("first_name", ""))

    # Always route an explicit panel request before other group handlers.
    # This keeps the main panel reachable even when group tools also have shortcuts.
    panel_request = bool(re.fullmatch(
        r"(?:(?:پنل\s*)+|پنل(?:\s+(?:گروه|مدیریت|ربات))?|منو|منوی ربات|menu|bot)"
        r"(?:\s+(?:رو|را))?"
        r"(?:\s+(?:بده|بیار بالا|بیار|باز کن|بازش کن|نمایش بده|بالا))?",
        lowered,
    ))
    if panel_request:
        # The public home panel is visible to every user in private chats and groups.
        # Privileged actions must validate permissions in their own handlers.
        send_public_panel(bot, chat_id, uid, chat=chat, sender=sender)
        return
    # Public text utilities are routed before group filters, trial gates and panel commands.
    # Each request produces one Persian bio or a user-bound, paginated font list.
    try:
        if handle_bio_request(bot, message):
            log_action(uid, "bio_request", text[:80])
            return
        if handle_font_request(bot, message):
            log_action(uid, "font_variants", text[:100])
            return
    except Exception:
        log.exception("Public bio/font utility failed")
        try:
            bot.send_message(chat_id, "⚠️ این درخواست کامل نشد؛ کمی بعد دوباره تلاش کن.")
        except Exception:
            pass
        return
    try:
        if handle_economy_market_message(bot, message):
            log_action(uid, "economy_market", text[:150])
            return
    except Exception:
        log.exception("Economy/VIP/market handler failed")
    try:
        if handle_support_message(bot, message):
            log_action(uid, "support", text[:150])
            return
    except Exception:
        log.exception("Support handler failed")
    if chat.get("type") in ("group", "supergroup"):
        try:
            register_group(message)
        except Exception:
            log.exception("Could not register observed group for the group picker")
    try:
        record_new_members(message)
    except Exception:
        # Invite tracking must never prevent welcome/leave messages or other group handlers.
        log.exception("Group invite tracking failed")
    try:
        record_group_activity(bot, message)
    except Exception:
        log.exception("Group activity/welcome handler failed")

    if chat.get("type") in ("group", "supergroup"):
        try:
            if handle_alias_admin_command(bot, message):
                log_action(uid, "custom_moderation_alias", text[:150])
                return
        except Exception:
            log.exception("Custom moderation alias configuration failed")
            bot.send_message(chat_id, "⚠️ ذخیره نام سفارشی انجام نشد؛ خطا ثبت شد.")
            return

    # Natural-language group settings are handled before content locks so
    # administrators can always unlock a group or change its title.
    if chat.get("type") in ("group", "supergroup"):
        try:
            if handle_group_control_message(bot, message):
                log_action(uid, "group_control", text[:180])
                return
        except Exception:
            log.exception("Group lock/title command failed")
            bot.send_message(chat_id, "⚠️ تنظیم گروه انجام نشد. مجوز مدیر و گزارش خطای هاست را بررسی کن.")
            return

    # Inline group actions live in main.py so common moderation commands do not
    # depend on a separate command module. Every destructive action requires a
    # verified admin of this exact group and a reply target.
    if chat.get("type") in ("group", "supergroup"):
        inline_send = None
        inline_edit = None
        inline_delete = lowered in ("حذف", "حذف پیام", "پاک کن", "پاک کردن پیام")
        inline_pin = lowered in ("پین", "سنجاق", "/pin")
        inline_unpin = lowered in ("برداشتن پین", "حذف پین", "برداشتن سنجاق", "/unpin")
        if text.startswith("ارسال متن "):
            inline_send = text[len("ارسال متن "):]
        elif text.startswith("ویرایش متن "):
            inline_edit = text[len("ویرایش متن "):]
        elif text.startswith("تغییر متن "):
            inline_edit = text[len("تغییر متن "):]
        if inline_send is not None or inline_edit is not None or inline_delete or inline_pin or inline_unpin:
            if is_group_admin(bot, chat_id, uid) is not True:
                bot.send_message(chat_id, "⛔ این عملیات فقط برای مدیر تأییدشده همین گروه است.")
                return
            if inline_send is not None:
                if not inline_send.strip():
                    bot.send_message(chat_id, "نمونه: «ارسال متن سلام به همه اعضا»")
                else:
                    try:
                        # No parse mode: the supplied text is sent exactly as written.
                        bot.send_message(chat_id, inline_send)
                    except Exception:
                        log.exception("Exact group text send failed")
                        bot.send_message(chat_id, "⚠️ ارسال متن انجام نشد؛ وضعیت دسترسی ارسال پیام را بررسی کن.")
                return
            reply = message.get("reply_to_message") or message.get("reply_to") or {}
            target_mid = reply.get("message_id") or reply.get("id")
            if target_mid is None:
                bot.send_message(chat_id, "برای حذف، ویرایش، پین یا برداشتن پین، ابتدا روی پیام موردنظر ریپلای کن.")
                return
            bot_id = str(TOKEN).split(":", 1)[0].strip()
            bot_member = None
            try:
                bot_member = bot.get_chat_member(chat_id, int(bot_id)) if bot_id.isdigit() else None
            except Exception:
                log.exception("Could not verify bot group permissions for inline action")
            if not _panel_status_is_admin(bot_member):
                bot.send_message(chat_id, "⚠️ ربات باید مدیر همین گروه باشد تا بتواند پیام‌ها را حذف یا مدیریت کند.")
                return
            try:
                if inline_delete:
                    bot.delete_message(chat_id, target_mid)
                    bot.send_message(chat_id, "🗑 پیام موردنظر حذف شد.")
                elif inline_pin:
                    bot.pin_chat_message(chat_id, target_mid, disable_notification=True)
                    bot.send_message(chat_id, "📌 پیام موردنظر سنجاق شد.")
                elif inline_unpin:
                    bot.unpin_chat_message(chat_id, target_mid)
                    bot.send_message(chat_id, "📌 سنجاق پیام برداشته شد.")
                else:
                    if not inline_edit.strip():
                        bot.send_message(chat_id, "متن جدید خالی است. نمونه: «ویرایش متن متن اصلاح‌شده»")
                        return
                    target_sender = reply.get("from") or reply.get("from_user") or reply.get("sender") or {}
                    if str(target_sender.get("id") or "") != bot_id:
                        bot.send_message(chat_id, "برای ویرایش، باید روی پیامی که خود ربات فرستاده ریپلای کنی.")
                        return
                    bot.edit_message_text(chat_id, target_mid, inline_edit)
                    bot.send_message(chat_id, "✏️ متن پیام ربات ویرایش شد.")
            except Exception:
                log.exception("Inline group delete/edit action failed")
                bot.send_message(chat_id, "⚠️ عملیات انجام نشد؛ مجوز حذف/ویرایش پیام و محدودیت‌های API بله را بررسی کن.")
            return

    # Group utility commands require a verified admin/owner of this exact group.
    if chat.get("type") in ("group", "supergroup"):
        try:
            if handle_group_tools_message(bot, message):
                log_action(uid, "group_tools_command", text[:150])
                return
        except Exception:
            log.exception("Group tools command failed")

    # Strict group content filter runs before normal commands and message handling.
    if moderate_group_content(bot, message):
        log_action(uid, "content_moderation", "deleted inappropriate, advertising or duplicate message")
        return

    if text.startswith("/start"):
        if is_owner:
            active, until = True, None
        else:
            active, until = access_status(uid)
            if not active:
                active, until = start_trial_once(uid)
        if not active:
            bot.send_message(
                chat_id,
                "⛔ دوره رایگان ۳روزه شما قبلاً استفاده شده یا پایان یافته است. "
                "برای تمدید با مالک ربات تماس بگیرید.",
                reply_markup=PUBLIC_PANEL_KEYBOARD,
            )
            return
        bot.send_message(
            chat_id,
            _render_start_message(sender, until),
            parse_mode="HTML",
            reply_markup=PUBLIC_PANEL_KEYBOARD,
        )
        log_action(uid, "start", "trial/access checked")
        return

    if chat.get("type") == "private" and is_owner:
        if text.startswith("تنظیم متن راهنما "):
            template = text[len("تنظیم متن راهنما "):].strip()
            if not template or len(template) > 5000:
                bot.send_message(chat_id, "متن راهنما باید بین ۱ تا ۵۰۰۰ نویسه باشد.")
            else:
                try:
                    _set_runtime_setting("help_text", template)
                    bot.send_message(chat_id, "✅ متن راهنما ذخیره شد؛ از این به بعد /help متن جدید را نشان می‌دهد.")
                    log_action(uid, "help_text_updated", str(len(template)))
                except Exception:
                    log.exception("Could not save help message template")
                    bot.send_message(chat_id, "⚠️ ذخیره متن راهنما انجام نشد.")
            return
        if lowered in ("راهنما پیش‌فرض", "راهنما پیشفرض"):
            try:
                _set_runtime_setting("help_text", "")
                bot.send_message(chat_id, "✅ راهنمای سفارشی پاک شد و راهنمای کامل داخلی فعال شد.")
            except Exception:
                log.exception("Could not reset help message template")
                bot.send_message(chat_id, "⚠️ بازنشانی راهنما انجام نشد.")
            return
        if lowered in ("پیش‌نمایش راهنما", "متن راهنما"):
            custom_help = _runtime_setting("help_text", "")
            bot.send_message(chat_id, _render_start_message(sender, None, custom_help) if custom_help else HELP, parse_mode="HTML")
            return
        if text.startswith("تنظیم متن استارت "):
            template = text[len("تنظیم متن استارت "):].strip()
            if not template or len(template) > 2500:
                bot.send_message(chat_id, "متن استارت باید بین ۱ تا ۲۵۰۰ نویسه باشد.")
            else:
                try:
                    _set_runtime_setting("start_text", template)
                    bot.send_message(chat_id, "✅ متن استارت ذخیره شد. از این به بعد /start با متن جدید پاسخ می‌دهد.")
                    log_action(uid, "start_text_updated", str(len(template)))
                except Exception:
                    log.exception("Could not save start message template")
                    bot.send_message(chat_id, "⚠️ ذخیره متن استارت انجام نشد؛ دیتابیس را بررسی کن.")
            return
        if lowered in ("استارت پیش‌فرض", "استارت پیشفرض"):
            try:
                _set_runtime_setting("start_text", START_MESSAGE_DEFAULT)
                bot.send_message(chat_id, "✅ متن استارت به نسخه پیش‌فرض برگشت.")
            except Exception:
                log.exception("Could not reset start message template")
                bot.send_message(chat_id, "⚠️ بازنشانی متن استارت انجام نشد.")
            return
        if lowered in ("پیش‌نمایش استارت", "متن استارت"):
            bot.send_message(chat_id, _render_start_message(sender, None), parse_mode="HTML")
            return

    if text.startswith("/help"):
        custom_help = _runtime_setting("help_text", "")
        help_body = _render_start_message(sender, None, custom_help) if custom_help else persian_help_text()
        bot.send_message(chat_id, help_body, parse_mode="HTML", reply_markup=PUBLIC_PANEL_KEYBOARD)
        return

    is_operator = is_owner or is_bot_admin(uid)

    # Owner-only subscription and channel commands must never fail silently.
    command_token = text.split(maxsplit=1)[0].split("@", 1)[0].casefold() if text else ""
    owner_only_tokens = {
        "/grant", "/grant_group", "/activate_group", "/addadmin", "/removeadmin",
        "/admins", "/gift", "/channel_info", "/channel_post", "/channel_delete",
        "/channel_pin", "/channel_unpin",
    }
    if command_token in owner_only_tokens and not is_owner:
        bot.send_message(chat_id, "⛔ این فرمان مدیریتی و مخصوص مالک اصلی ربات است؛ دسترسی لازم را نداری.")
        return

    # Persian natural-language aliases for owner-only channel tools.
    if is_owner and chat.get("type") == "private":
        channel_aliases = (
            ("اطلاعات کانال ", "/channel_info "),
            ("ارسال پست کانال ", "/channel_post "),
            ("حذف پست کانال ", "/channel_delete "),
            ("سنجاق پست کانال ", "/channel_pin "),
            ("برداشتن سنجاق کانال ", "/channel_unpin "),
        )
        for phrase, command in channel_aliases:
            if lowered.startswith(normalize(phrase)):
                text = command + text[len(phrase):]
                lowered = normalize(text)
                break

    if text.startswith("/channel_") and not is_owner:
        bot.send_message(chat_id, "⛔ مدیریت کانال فقط در اختیار مالک اصلی ربات است.")
        return
    if text.startswith("/channel_") and is_owner and chat.get("type") != "private":
        bot.send_message(chat_id, "برای امنیت، فرمان‌های مدیریت کانال را فقط در گفت‌وگوی خصوصی ربات اجرا کن.")
        return
    if is_owner and chat.get("type") == "private" and text.startswith("/channel_"):
        try:
            if owner_channel_command(bot, chat_id, text):
                log_action(uid, "owner_channel_command", text.split()[0])
                return
        except Exception as exc:
            log.exception("Owner channel operation failed")
            bot.send_message(chat_id, "⚠️ عملیات کانال انجام نشد. شناسه کانال، مدیر بودن ربات و مجوز لازم را بررسی کن.")
            return

    add_admin_requested = text.startswith("/addadmin") or lowered.startswith("افزودن ادمین") or lowered.startswith("افزودن مدیر")
    remove_admin_requested = text.startswith("/removeadmin") or lowered.startswith("حذف ادمین") or lowered.startswith("حذف مدیر")
    list_admins_requested = text.startswith("/admins") or lowered in {"فهرست مدیران", "لیست مدیران", "مدیران ربات"}
    if add_admin_requested or remove_admin_requested or list_admins_requested:
        if not is_owner:
            bot.send_message(chat_id, "⛔ افزودن و حذف مدیر ربات فقط در اختیار مالک اصلی است.")
            return
        if list_admins_requested:
            rows = list_bot_admins()
            if not rows:
                bot.send_message(chat_id, "👑 هنوز مدیر اضافه‌ای ثبت نشده است.")
            else:
                lines = ["👑 <b>فهرست مدیران ربات</b>", "━━━━━━━━━━━━━━━━━━"]
                for index, row in enumerate(rows, 1):
                    lines.append(f"{index}. <code>{html.escape(str(row['user_id']))}</code>")
                bot.send_message(chat_id, "\n".join(lines), parse_mode="HTML")
            return
        parts = text.split()
        reply = message.get("reply_to_message") or message.get("reply_to") or {}
        replied_user = reply.get("from") or reply.get("from_user") or reply.get("sender") or {}
        if text.startswith("/"):
            command = parts[0].split("@", 1)[0]
            target_id = str(parts[1]) if len(parts) > 1 else str(replied_user.get("id") or "")
        else:
            command = "/addadmin" if add_admin_requested else "/removeadmin"
            target_id = str(parts[2]) if len(parts) > 2 else str(replied_user.get("id") or "")
        if not target_id.isdigit():
            bot.send_message(chat_id, "فرمت: /addadmin USER_ID یا «افزودن ادمین USER_ID»؛ همچنین می‌توانی روی پیام کاربر ریپلای کنی.")
            return
        if target_id == str(uid) or (OWNER_ID and target_id == str(OWNER_ID)):
            bot.send_message(chat_id, "مالک اصلی از قبل بالاترین سطح دسترسی را دارد.")
            return
        if command == "/addadmin":
            add_bot_admin(target_id, uid)
            log_action(uid, "add_bot_admin", target_id)
            bot.send_message(chat_id, f"✅ مدیر ربات با شناسه <code>{html.escape(target_id)}</code> اضافه شد.", parse_mode="HTML")
        else:
            removed = remove_bot_admin(target_id)
            log_action(uid, "remove_bot_admin", target_id)
            bot.send_message(chat_id, "✅ مدیر حذف شد." if removed else "این شناسه در فهرست مدیران نبود.")
        return

    if text.startswith("/myid"):
        bot.send_message(
            chat_id,
            f"🆔 شناسه عددی شما: <code>{html.escape(str(uid))}</code>\n"
            "برای مالک اصلی، این مقدار را در Render در متغیر <code>BALE_OWNER_ID</code> ثبت کن؛ توکن ربات را در چت نفرست.",
            parse_mode="HTML",
        )
        return

    if text.startswith("/status"):
        active, until = access_status(uid)
        if not active and not until:
            bot.send_message(chat_id, "دوره آزمایشی شما هنوز شروع نشده است. /start را بزنید.")
            return
        end = until.astimezone(TIMEZONE).strftime("%Y/%m/%d %H:%M") if until else "ندارد"
        bot.send_message(chat_id, f"وضعیت: {'فعال' if active else 'منقضی'}\nاعتبار تا: {end}")
        return

    if text.startswith("/panel"):
        # Slash aliases follow the same authorization policy as Persian panel requests.
        if _panel_request_allowed(bot, chat, sender):
            send_public_panel(bot, chat_id, uid, chat=chat, sender=sender)
        return

    if text.startswith("/ping"):
        bot.send_message(chat_id, "🟢 MASIH GUARD فعال است و پیام را دریافت می‌کند.")
        return

    activation_match = re.fullmatch(r"فعال(?:‌| )سازی\s+(\d{1,5})", text)
    if text.startswith("/activate_group"):
        activation_parts = text.split()
        if len(activation_parts) == 2:
            activation_match = re.fullmatch(r"(\d{1,5})", activation_parts[1])
            target_group_id = str(chat_id)
            activation_days = int(activation_parts[1]) if activation_match else 0
        elif len(activation_parts) == 3 and activation_parts[1].lstrip("-").isdigit() and activation_parts[2].isdigit():
            activation_match = True
            target_group_id = activation_parts[1]
            activation_days = int(activation_parts[2])
        else:
            activation_match = None
    else:
        target_group_id = str(chat_id)
        activation_days = int(activation_match.group(1)) if activation_match else 0
    if text.startswith("/activate_group") and not activation_match:
        bot.send_message(chat_id, "فرمت: «ثبت اشتراک گروه شناسه‌گروه تعدادروز» یا داخل همان گروه «فعال‌سازی تعدادروز». تعداد روز بین ۱ تا ۳۶۵۰۰ باشد.")
        return
    if activation_match:
        days = activation_days
        if not is_owner:
            bot.send_message(chat_id, "⛔ فعال‌سازی اشتراک گروه فقط در اختیار مالک اصلی ربات است.")
        elif days < 1 or days > 36500:
            bot.send_message(chat_id, "تعداد روز باید بین ۱ تا ۳۶۵۰۰ باشد.")
        elif target_group_id == str(chat_id) and chat.get("type") not in ("group", "supergroup"):
            bot.send_message(chat_id, "برای فعال‌سازی همان گروه، دستور را داخل گروه بفرست؛ برای گروه دیگر بنویس: «ثبت اشتراک گروه شناسه گروه تعداد روز».")
        else:
            try:
                until = grant_group_access(target_group_id, days)
                log_action(uid, "grant_group_access", f"{target_group_id} +{days} days")
                bot.send_message(chat_id, f"✅ اشتراک گروه <code>{html.escape(target_group_id)}</code> برای <b>{days}</b> روز تمدید شد.\nاعتبار تا: <b>{until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}</b>", parse_mode="HTML")
            except Exception:
                log.exception("Persian group activation failed")
                bot.send_message(chat_id, "⚠️ گروه در پایگاه داده ثبت نشده است؛ یک‌بار دیگر پس از ثبت گروه تلاش کن.")
        return

    if command_token == "/grant_group":
        parts = text.split()
        if len(parts) == 3 and parts[1].lstrip("-").isdigit() and parts[2].isdigit() and 1 <= int(parts[2]) <= 36500:
            try:
                until = grant_group_access(parts[1], int(parts[2]))
                log_action(uid, "grant_group_access", f"{parts[1]} +{parts[2]} days")
                bot.send_message(chat_id, f"✅ اشتراک گروه <code>{html.escape(parts[1])}</code> تمدید شد تا <b>{until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}</b>.", parse_mode="HTML")
            except Exception:
                log.exception("Owner group subscription extension failed")
                bot.send_message(chat_id, "⚠️ گروه هنوز ثبت نشده یا تمدید ناموفق بود. ابتدا ربات باید در گروه پیام دریافت کند.")
        else:
            bot.send_message(chat_id, "فرمت: «تمدید اشتراک گروه شناسه‌گروه تعدادروز»؛ تعداد روز بین ۱ تا ۳۶۵۰۰.")
        return

    if command_token == "/owner_stats":
        if not is_operator:
            bot.send_message(chat_id, "⛔ این بخش مدیریتی است و فقط مالک یا مدیر ربات اجازه مشاهده آن را دارد.")
            return
        with connect() as db:
            count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        bot.send_message(chat_id, f"👑 تعداد کاربران ثبت‌شده: <b>{count}</b>", parse_mode="HTML")
        return

    if command_token == "/grant":
        parts = text.split()
        if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit() and 1 <= int(parts[2]) <= 36500:
            try:
                until = grant_access(parts[1], int(parts[2]))
                log_action(uid, "grant_access", f"{parts[1]} +{parts[2]} days")
                bot.send_message(chat_id, f"✅ دسترسی کاربر <code>{html.escape(parts[1])}</code> برای <b>{int(parts[2])}</b> روز تمدید شد.\nاعتبار تا: <b>{until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}</b>", parse_mode="HTML")
            except Exception:
                log.exception("Owner user access extension failed")
                bot.send_message(chat_id, "⚠️ تمدید دسترسی کاربر انجام نشد؛ وضعیت حساب و گزارش خطا را بررسی کن.")
        else:
            bot.send_message(chat_id, "فرمت: «تمدید اعتبار کاربر شناسه‌کاربر تعدادروز»؛ تعداد روز بین ۱ تا ۳۶۵۰۰.")
        return

    if handle_group_message(bot, message):
        log_action(uid, "group_command", text[:150])
        return

    if chat.get("type") in ("group", "supergroup"):
        if handle_group_access_admin_command(bot, message):
            log_action(uid, "group_entry_setting", text[:150])
            return
        if check_member_access(bot, message):
            log_action(uid, "group_entry_requirement", "join or invite requirement")
            return
        if text.casefold() in {"مینی اپ", "مینی‌اپ", "بازکردن مینی اپ", "مرکز بازی"} or text.startswith("/miniapp"):
            if not MINI_APP_URL:
                bot.send_message(chat_id, "⚠️ نشانی مینی‌اپ هنوز در تنظیمات هاست ثبت نشده است.")
            else:
                bot.send_message(
                    chat_id,
                    "📱 <b>مرکز بازی و خدمات MASIH GUARD</b>\nبرای اجرای بازی‌های واقعی همین گروه، مینی‌اپ را باز کن.",
                    parse_mode="HTML",
                    reply_markup={"inline_keyboard": [[{"text": "🚀 باز کردن مینی‌اپ", "web_app": {"url": MINI_APP_URL}}]]},
                )
            return
        if text.casefold() in {"بازی", "بازی ها", "بازی‌ها", "گیم"} or text.startswith("/games") or text.startswith("/game"):
            if not ensure_group_trial(bot, message):
                return
            from games import games_menu, games_keyboard
            rows = games_keyboard()[:-1] + extended_games_keyboard()[:-1] + free_arcade_keyboard()[:-2] + [PANEL_BACK_KEYBOARD["inline_keyboard"][0]]
            bot.send_message(chat_id, games_menu() + "\n\n" + extended_games_menu() + "\n\n" + free_arcade_menu_text(),
                             parse_mode="HTML", reply_markup={"inline_keyboard": rows})
            log_action(uid, "open_games_menu", "combined interactive games panel")
            return
        if handle_media_message(bot, message):
            log_action(uid, "media_queue", "audio/video added to group queue")
            return
        if handle_extended_games_message(bot, message):
            log_action(uid, "extended_chat_game", text[:100])
            return
        if handle_games_message(bot, message):
            log_action(uid, "chat_game", text[:100])
            return

    if chat.get("type") in ("group", "supergroup"):
        mafia_requested = text.startswith("/mafia") or detect_mafia_start(text) or lowered in {"مافیا", "مافیای آنلاین"}
        games_requested = text.startswith("/games") or text.startswith("/game") or lowered in {"بازی", "بازی ها", "بازی‌ها", "گیم"}
        if mafia_requested or games_requested:
            if not ensure_group_trial(bot, message):
                return
            if mafia_requested:
                group_admin = is_group_admin(bot, chat_id, uid)
                if not (is_owner or is_bot_admin(uid) or group_admin is True):
                    bot.send_message(chat_id, "⛔ فقط مالک ربات یا مدیر تأییدشده همین گروه می‌تواند پنل شروع مافیا را باز کند.")
                    return
                mafia_message = dict(message)
                mafia_message["text"] = "/mafia"
                if handle_mafia_message(bot, mafia_message):
                    log_action(uid, "assistant_mafia_start" if detect_mafia_start(text) else "mafia_command", text[:100])
                    return

    # Reply to any private text, or to group messages explicitly addressed to the bot.
    # This prevents ordinary questions from being silently dropped.
    if not text.startswith("/"):
        addressed_text = extract_addressed_text(message)
        if addressed_text is not None:
            try:
                answer = ask_ai(addressed_text) if AI_API_KEY else reply_for_text(addressed_text, owner=is_owner)
                bot.send_message(chat_id, answer, parse_mode="HTML")
                log_action(uid, "assistant_reply", addressed_text[:150])
            except Exception:
                log.exception("Assistant response delivery failed")
                try:
                    bot.send_message(chat_id, "پیامت دریافت شد؛ پاسخ‌گو موقتاً با خطا روبه‌رو شده است. دوباره تلاش کن.")
                except Exception:
                    log.exception("Fallback assistant reply delivery failed")
            return

    # Only recognized commands and active game actions are handled below.
    active, _ = access_status(uid)
    if not active and not is_owner:
        # Only recognized commands receive a response; ordinary chat stays silent.
        if text.startswith("/") or lowered == "فال":
            bot.send_message(
                chat_id,
                "⛔ برای استفاده از این قابلیت، ابتدا /start را بزنید یا اشتراک را تمدید کنید.",
            )
        return

    if handle_private_font_message(bot, message):
        log_action(uid, "font_variants", text[:100])
        return

    if text.startswith("/calendar") or text.startswith("/date"):
        send_calendar(bot, chat_id)
        return

    try:
        if handle_mafia_message(bot, message):
            log_action(uid, "mafia_command", text[:100])
            return
    except Exception:
        # A non-command chat message must not crash the update loop if the
        # optional game database is temporarily unavailable.
        log.exception("Mafia message handler failed")

    if text.startswith("/games") or text.startswith("/game") or lowered in {"بازی", "بازی ها", "بازی‌ها", "گیم"}:
        from games import games_menu, games_keyboard
        rows = games_keyboard()[:-1] + extended_games_keyboard()[:-1] + free_arcade_keyboard()[:-2] + [PANEL_BACK_KEYBOARD["inline_keyboard"][0]]
        bot.send_message(chat_id, games_menu() + "\n\n" + extended_games_menu() + "\n\n" + free_arcade_menu_text(), parse_mode="HTML",
                         reply_markup={"inline_keyboard": rows})
        log_action(uid, "open_games_menu", "combined 10-game interactive panel")
        return


    # A standalone fortune request returns a designed Persian image card.
    if lowered in {"فال", "/fortune"}:
        card_path = None
        try:
            card_path, title, fortune = create_fortune_card()
            bot.send_photo(
                chat_id,
                card_path,
                caption=f"🔮 <b>فال شما | {html.escape(title)}</b>\n『 Masih Hackring 』",
                parse_mode="HTML",
            )
            log_action(uid, "fortune_card", title)
        except Exception:
            log.exception("Could not create or send fortune image")
            bot.send_message(
                chat_id,
                "🔮 <b>فال امروز شما</b>\n" +
                "امروز فرصت خوبی برای یک شروع کوچک و سنجیده است. با آرامش تصمیم بگیر و به تلاش خودت تکیه کن.\n" +
                "<i>این فال برای سرگرمی و الهام است.</i>",
                parse_mode="HTML",
            )
        finally:
            if card_path:
                try:
                    os.remove(card_path)
                except OSError:
                    pass
        return

    # Unknown ordinary chat messages are intentionally ignored. Only known commands respond.

    if text.startswith("/"):
        bot.send_message(chat_id, "این فرمان در نسخه فعلی فعال نیست. برای دیدن فرمان‌های موجود /help را بزنید.")


def main():
    global SHUTDOWN_REQUESTED
    if not TOKEN:
        raise SystemExit(
            "خطا: متغیر محیطی BALE_BOT_TOKEN تنظیم نشده است؛ "
            "توکن را در کد یا GitHub قرار ندهید."
        )
    init_db()
    init_economy_market()
    init_support()
    init_mafia_db()
    health_server = start_health_server()
    bot = BaleClient()
    offset = get_poll_offset()
    HEALTH_STATE["last_poll"] = time.monotonic()
    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)
    log.info("MASIH GUARD BALE polling started (saved offset=%s)", offset)
    retry_delay = 2
    while not SHUTDOWN_REQUESTED:
        try:
            updates = bot.get_updates(offset=offset, timeout=POLL_TIMEOUT)
            HEALTH_STATE["last_poll"] = time.monotonic()
            HEALTH_STATE["last_error"] = ""
            retry_delay = 2
            for update in updates:
                if SHUTDOWN_REQUESTED:
                    break
                next_offset = int(update.get("update_id", 0)) + 1
                HEALTH_STATE["last_update_id"] = next_offset - 1
                HEALTH_STATE["last_update_kind"] = (
                    "callback_query" if update.get("callback_query") else
                    "channel_post" if (update.get("channel_post") or update.get("edited_channel_post")) else
                    "message" if (update.get("message") or update.get("edited_message")) else
                    "other"
                )
                log.info("Received update_id=%s kind=%s", next_offset - 1, HEALTH_STATE["last_update_kind"])
                # Advance the polling cursor for every update before any handler
                # can continue to the next loop iteration. Otherwise callback
                # branches using "continue" replay the same callback forever.
                offset = next_offset
                set_poll_offset(offset)
                HEALTH_STATE["updates"] += 1
                callback = update.get("callback_query")
                if callback:
                    try:
                        if handle_font_callback(bot, callback):
                            continue
                        if handle_support_callback(bot, callback):
                            continue
                    except Exception:
                        log.exception("Support callback failed")
                    try:
                        if handle_group_tools_callback(bot, callback):
                            continue
                    except Exception:
                        log.exception("Group tools callback failed")
                    try:
                        callback_message = callback.get("message") or {}
                        callback_chat = callback_message.get("chat") or {}
                        callback_actor = callback.get("from") or callback.get("from_user") or {}
                        # Panel callbacks must be authorized against their opener
                        # before any unrelated group-entry gate can consume them.
                        if handle_panel_callback(bot, callback):
                            continue
                        if reject_non_controller_panel_callback(bot, callback):
                            continue
                        if callback_chat.get("type") in ("group", "supergroup") and check_member_access(
                            bot, {"chat": callback_chat, "from": callback_actor}
                        ):
                            continue
                        if handle_minesweeper_callback(bot, callback):
                            continue
                        if handle_free_arcade_callback(bot, callback):
                            continue
                        if handle_extended_games_callback(bot, callback):
                            continue
                        if handle_media_callback(bot, callback):
                            continue
                        if not handle_games_callback(bot, callback):
                            handle_mafia_callback(bot, callback)
                    except Exception:
                        log.exception("Mafia callback handler failed")
                channel_post = update.get("channel_post") or update.get("edited_channel_post")
                if channel_post:
                    try:
                        handle_channel_post(bot, channel_post)
                    except Exception:
                        log.exception("Channel post handler failed")
                message = update.get("message") or update.get("edited_message")
                if message:
                    try:
                        handle_message(bot, message)
                    except Exception:
                        log.exception("Message handler failed")
                # The update cursor was advanced before dispatch so callback
                # "continue" branches cannot cause the same update to replay.
            try:
                mafia_tick(bot)
            except Exception:
                log.exception("Mafia phase scheduler failed")
            try:
                run_daily_reports(bot)
            except Exception:
                log.exception("Daily VIP group reports scheduler failed")
        except KeyboardInterrupt:
            SHUTDOWN_REQUESTED = True
        except Exception as exc:
            safe_error = str(exc).replace(TOKEN, "[REDACTED]") if TOKEN else str(exc)
            HEALTH_STATE["last_error"] = safe_error[:300]
            if "terminated by other getupdates request" in safe_error.casefold():
                log.error("Polling conflict: another process is using this Bale token. Stop the duplicate deployment.")
            else:
                log.error("Polling error: %s; retrying in %s seconds", safe_error[:300], retry_delay)
            if not SHUTDOWN_REQUESTED:
                time.sleep(retry_delay)
            retry_delay = min(60, retry_delay * 2)
    try:
        if hasattr(bot, "close"):
            bot.close()
    except Exception:
        log.warning("Could not close Bale API session cleanly")
    try:
        health_server.shutdown()
        health_server.server_close()
    except Exception:
        pass
    log.info("MASIH GUARD BALE stopped cleanly")


if __name__ == "__main__":
    main()
