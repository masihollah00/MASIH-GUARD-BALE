"""MASIH GUARD BALE — independent Bale bot polling entry point."""
import logging
import time
import requests
import html
import os
import signal
from datetime import datetime, timedelta, timezone

from bale_api import BaleClient
from calendar_service import format_today, observance_image_url
from config import (
    TOKEN, OWNER_ID, OWNER_USERNAME, POLL_TIMEOUT, TIMEZONE,
    AI_API_KEY, AI_BASE_URL, AI_MODEL, DB_PATH,
)
from fortune_service import create_fortune_card
from owner_payments import init_owner_payments_db, create_request as create_owner_payment_request, get_request as get_owner_payment_request, decide_request as decide_owner_payment_request, approve_and_extend_group as approve_owner_payment_and_extend, cancel_undelivered_request, PLANS as OWNER_PAYMENT_PLANS
from diamond_wallet import (
    init_diamond_db, get_balance as diamond_balance, claim_first_start,
    claim_daily, reward_referral, send_owner_gift, redeem_group_subscription,
)
from database import (
    init_db, upsert_user, start_trial_once, access_status,
    grant_access, grant_group_access, log_action, connect,
    add_bot_admin, remove_bot_admin, is_bot_admin, list_bot_admins,
    get_poll_offset, set_poll_offset,
)
from mafia_engine import (
    init_mafia_db, handle_callback as handle_mafia_callback,
    handle_message as handle_mafia_message, tick as mafia_tick,
)
from moderation_service import handle_group_message, handle_private_font_message, ensure_group_trial, is_group_admin, moderate_group_content
from assistant_service import knowledge_text, detect_mafia_start, normalize, local_answer
from games import handle_callback as handle_games_callback, start_game as handle_games_message
from extended_games import handle_callback as handle_extended_games_callback, handle_message as handle_extended_games_message, menu as extended_games_menu, keyboard as extended_games_keyboard
from media_service import handle_callback as handle_media_callback, handle_message as handle_media_message
from channel_service import handle_channel_post, owner_channel_command
from bot_responder import extract_addressed_text, reply_for_text
from group_controls import handle_group_control_message
from group_tools_service import record_group_activity, handle_group_tools_message, handle_group_tools_callback
from group_access import handle_admin_command as handle_group_access_admin_command, check_member_access, record_new_members, register_group
from global_platform import init_platform_db
from enterprise_platform import (
    init_enterprise_db, enterprise_snapshot, list_incidents, list_audit, feature_catalog,
)
from global_features import (
    init_global_features_db, record_global_message, global_stats, leaderboard,
    toggle_ai_memory, ai_memory_enabled, get_ai_context, save_ai_exchange,
    create_referral_code, redeem_referral, market_snapshot, format_market_message,
    record_runtime_poll, record_runtime_error, runtime_snapshot,
)
from market_service import (
    init_market_db, market_snapshot, format_market_message, detect_market_query,
    market_enabled, toggle_market_enabled, allow_market_reply, group_vip_active,
)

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
        request_path = self.path.split("?", 1)[0]
        if request_path not in ("/", "/health", "/healthz"):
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


BRAND = "『 Masih Hackring 』"
BOT_DISPLAY_NAME = "مدیریت گروه | 𝑴𝒂𝒔𝒊𝒉 𝑯𝒂𝒄𝒌𝒆𝒓𝒊𝒏𝒈"
CREATOR_ID = "@masih_Hack"
# Bale-native profile URL so the button opens the creator's private chat/profile.
CREATOR_PROFILE = "https://ble.ir/masih_Hack"
CREATOR_WEBSITE = "https://masihollah00.github.io/neon-portfolio/"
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
        [{"text": "💎 فروشگاه اشتراک", "callback_data": "mg:plans"}],
        [{"text": "🛡️ مدیریت گروه", "callback_data": "mg:group"}, {"text": "🧰 ابزارهای کاربردی", "callback_data": "mg:tools"}],
        [{"text": "✍️ ۲۰۰ سبک نوشتاری", "callback_data": "mg:fonts"}, {"text": "🎧 مرکز رسانه", "callback_data": "mg:media"}],
        [{"text": "📢 مدیریت کانال", "callback_data": "mg:channel"}, {"text": "🚪 محافظ ورود", "callback_data": "mg:entry"}],
        [{"text": "🔞 محافظ محتوای گروه", "callback_data": "mg:moderation"}, {"text": "🤖 گفت‌وگو با ربات", "callback_data": "mg:assistant"}],
        [{"text": "🧠 MASIH AI پیشرفته", "callback_data": "mg:ai_global"}],
        [{"text": "🌐 مرکز هوشمند جهانی", "callback_data": "mg:global_center"}],
        [{"text": "🏛️ مرکز فرماندهی سازمانی GLOBAL", "callback_data": "mg:enterprise"}],
        [{"text": "🎭 بازی مافیا", "callback_data": "mg:mafia"}, {"text": "🔮 فال تصویری", "callback_data": "mg:fortune"}],
        [{"text": "📅 تقویم و مناسبت‌ها", "callback_data": "mg:calendar"}, {"text": "📚 راهنمای کامل", "callback_data": "mg:help"}],
        [{"text": "👑 پنل مالک و مدیریت", "callback_data": "mg:owner"}, {"text": "📋 فهرست همه فرمان‌ها", "callback_data": "mg:commands"}],
        [{"text": "👥 گروه‌های ثبت‌شده", "callback_data": "mg:groups"}],
        [{"text": "🌐 وب‌سایت سازنده", "url": CREATOR_WEBSITE}],
        [{"text": "✉️ ارتباط با سازنده", "url": CREATOR_PROFILE}],
    ]
}
PANEL_BACK_KEYBOARD = {"inline_keyboard": [[{"text": "بازگشت به صفحه قبل", "callback_data": "mg:back"}]]}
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
▫️ خوشامدگویی و خداحافظی هنگام ورود/خروج عضو؛ روشن/خاموش از پنل گروه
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
▫️ <code>فونت مسیح</code> — ۲۰۰ نمونه قابل کپی؛ برای هر نام یا متن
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
▫️ پرسش‌های عمومی دستیار از سرویس AI_API_KEY استفاده می‌کنند؛ بدون کلید فقط دانش داخلی پاسخ می‌دهد.

<b>🌐 مرکز هوشمند جهانی</b>
▫️ آمار فعالیت و رتبه‌بندی اعضا بر پایه داده‌های ثبت‌شده پس از نصب
▫️ حافظه دستیار با رضایت مدیر/کاربر؛ به‌صورت پیش‌فرض خاموش
▫️ کد دعوت اختصاصی؛ پاداش ۳۰روزه برای دعوت معتبر کاربر تازه‌وارد
▫️ قیمت رمزارزهای منتخب از CoinGecko؛ نرخ ارز و طلا هنوز منبع معتبر متصل ندارند
▫️ فرمان‌های گروه: «حافظه گروه روشن»، «حافظه گروه خاموش»، «حافظه گروه وضعیت» — فقط مدیر گروه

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
▫️ <code>/channel_info @channel</code> — اطلاعات کانال
▫️ <code>/channel_post @channel | متن</code> — انتشار پست
▫️ <code>/channel_delete @channel MESSAGE_ID</code> — حذف پست
▫️ <code>/channel_pin @channel MESSAGE_ID</code> و <code>/channel_unpin @channel</code> — مدیریت سنجاق

<b>🎟️ اشتراک</b>
▫️ هر گروه فقط یک‌بار ۳ روز فرصت رایگان مستقل دارد.
▫️ خروج و ورود اعضا زمان اشتراک گروه را از نو شروع نمی‌کند.
▫️ اعتبار شخصی و اعتبار گروه دو سیستم جداگانه‌اند.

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


# Keep one main panel message per chat during the running process.
# Repeated taps on the persistent "پنل" button reuse this message instead of
# creating an unlimited stack of identical menus.
PANEL_MESSAGE_IDS = {}
PANEL_MESSAGE_SECTIONS = {}
PANEL_MESSAGE_OWNERS = {}

PANEL_AUX_MESSAGE_IDS = {}

PANEL_HISTORY = {}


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


def send_public_panel(bot, chat_id, controller_id=None):
    """Reuse the same root panel message; never delete/repost it on a panel tap."""
    existing_id, _ = _load_panel_state(chat_id)
    old_aux_id = _load_panel_aux_message(chat_id)

    if existing_id is not None:
        try:
            bot.edit_message_text(
                chat_id, existing_id, PUBLIC_PANEL_TEXT,
                parse_mode="HTML", reply_markup=PANEL_INLINE_KEYBOARD,
            )
            _save_panel_state(chat_id, existing_id, "home")
            _save_panel_owner(chat_id, controller_id)
            _clear_panel_history(chat_id)
            if old_aux_id is not None and str(old_aux_id) != str(existing_id):
                try:
                    bot.delete_message(chat_id, old_aux_id)
                except Exception:
                    log.debug("Could not remove legacy auxiliary panel page", exc_info=True)
            _clear_panel_aux_message(chat_id)
            return
        except Exception as exc:
            error_text = str(exc).casefold()
            if "message is not modified" in error_text:
                # Bale may reject a no-op edit. The original panel is already
                # correct, so keep its ID and do not send another message.
                _save_panel_state(chat_id, existing_id, "home")
                _save_panel_owner(chat_id, controller_id)
                _clear_panel_aux_message(chat_id)
                return
            missing_message = any(marker in error_text for marker in (
                "message to edit not found",
                "message not found",
                "message_id_invalid",
                "message id not found",
            ))
            if not missing_message:
                # A timeout/temporary API error is not proof that the message
                # disappeared. Sending a replacement here can create duplicates.
                log.warning("Stored panel edit failed; keeping the existing panel ID", exc_info=True)
                return
            log.warning("Stored panel no longer exists; creating one replacement", exc_info=True)

    result = bot.send_message(
        chat_id, PUBLIC_PANEL_TEXT, parse_mode="HTML",
        reply_markup=PANEL_INLINE_KEYBOARD,
    )
    message_id = None
    if isinstance(result, dict):
        message_id = result.get("message_id")
        if message_id is None and isinstance(result.get("message"), dict):
            message_id = result["message"].get("message_id")
    if message_id is not None:
        _save_panel_state(chat_id, message_id, "home")
        _save_panel_owner(chat_id, controller_id)
        _clear_panel_history(chat_id)
        _clear_panel_aux_message(chat_id)
    else:
        log.error("Bale sendMessage returned no message_id; panel message state was not saved")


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
    active_message_id, _ = _load_panel_state(chat_id)
    active_aux_id = _load_panel_aux_message(chat_id)
    is_active_panel_message = active_message_id is not None and str(active_message_id) == str(message_id)
    is_active_aux_message = active_aux_id is not None and str(active_aux_id) == str(message_id)
    if not (is_active_panel_message or is_active_aux_message):
        return False
    controller_id = _load_panel_owner(chat_id)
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
    stored_message_id, stored_section = _load_panel_state(chat_id)
    auxiliary_message_id = _load_panel_aux_message(chat_id)
    is_main_panel_message = stored_message_id is not None and str(stored_message_id) == str(message_id)
    is_auxiliary_panel_message = auxiliary_message_id is not None and str(auxiliary_message_id) == str(message_id)
    controller_id = _load_panel_owner(chat_id)
    if (
        uid is None
        or message_id is None
        or not (is_main_panel_message or is_auxiliary_panel_message)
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

    if callback_id:
        try:
            bot.answer_callback(callback_id)
        except Exception:
            log.debug("Could not acknowledge panel callback", exc_info=True)

    # VIP purchase buttons are real actions, not decorative plan labels.
    if data.startswith("mg:vipcash:"):
        raw_months = data.rsplit(":", 1)[-1]
        if not raw_months.isdigit() or int(raw_months) not in OWNER_PAYMENT_PLANS:
            bot.send_message(chat_id, "طرح اشتراک معتبر نیست؛ فروشگاه را دوباره باز کن.")
            return True
        if chat.get("type") not in ("group", "supergroup"):
            bot.send_message(chat_id, "برای خرید اشتراک یک گروه، پنل را داخل همان گروه باز کن و دکمه طرح موردنظر را بزن.")
            return True
        if not (is_owner or is_group_admin(bot, chat_id, uid) is True):
            bot.send_message(chat_id, "⛔ فقط مالک یا مدیر تأییدشده همین گروه می‌تواند درخواست اشتراک ثبت کند.")
            return True
        if not OWNER_ID:
            bot.send_message(chat_id, "⚠️ شناسه عددی سازنده در تنظیمات هاست ثبت نشده است؛ درخواست پرداخت فعلاً در دسترس نیست.")
            return True
        months = int(raw_months)
        plan = OWNER_PAYMENT_PLANS[months]
        request_id = None
        try:
            request_id = create_owner_payment_request(DB_PATH, uid, chat_id, months)
            owner_text = (
                "💎 <b>MASIH GUARD VIP | درخواست جدید</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                f"🧾 شماره درخواست: <code>#{request_id}</code>\n"
                f"👤 شناسه درخواست‌دهنده: <code>{html.escape(str(uid))}</code>\n"
                f"👥 شناسه گروه: <code>{html.escape(str(chat_id))}</code>\n"
                f"⭐ پلن: <b>{months} ماه / {plan['days']} روز</b>\n"
                f"💳 مبلغ: <b>{plan['amount_toman']:,} تومان</b>\n\n"
                "پس از هماهنگی خصوصی و بررسی پرداخت:\n"
                f"<code>/approve_payment {request_id}</code>\n"
                f"<code>/reject_payment {request_id}</code>"
            )
            bot.send_message(OWNER_ID, owner_text, parse_mode="HTML")
        except Exception:
            log.exception("VIP owner notification failed")
            if request_id is not None:
                try:
                    cancel_undelivered_request(DB_PATH, request_id)
                except Exception:
                    log.exception("Could not mark undelivered VIP request")
            bot.send_message(chat_id, "⚠️ ارسال درخواست به پیوی سازنده انجام نشد. از مسیر ارتباط با سازنده در فروشگاه VIP پیام بده.")
            return True

        log_action(uid, "owner_payment_request_created", f"request={request_id} group={chat_id} months={months} amount={plan['amount_toman']}")
        try:
            bot.send_message(
                chat_id,
                f"💎 درخواست VIP #{request_id} برای سازنده ارسال شد.\n"
                f"پلن {months} ماهه | {plan['amount_toman']:,} تومان\n"
                "هماهنگی و پرداخت فقط در پیوی سازنده انجام می‌شود. فعال‌سازی پس از تأیید دستی مالک است.\n"
                "درگاه و لینک پرداخت خودکار وجود ندارد."
            )
        except Exception:
            log.exception("Buyer notification failed after owner received VIP request")
        return True

    if data.startswith("mg:vipdiamond:"):
        raw_months = data.rsplit(":", 1)[-1]
        if not raw_months.isdigit() or not 1 <= int(raw_months) <= 12:
            bot.send_message(chat_id, "مدت اشتراک الماسی معتبر نیست.")
            return True
        if chat.get("type") not in ("group", "supergroup"):
            bot.send_message(chat_id, "برای خرید با الماس، پنل را داخل گروه موردنظر باز کن.")
            return True
        if not (is_owner or is_group_admin(bot, chat_id, uid) is True):
            bot.send_message(chat_id, "⛔ فقط مالک یا مدیر تأییدشده همین گروه می‌تواند اشتراک بخرد.")
            return True
        months = int(raw_months)
        try:
            result = redeem_group_subscription(DB_PATH, uid, chat_id, months)
            if not result["ok"]:
                if result["reason"] == "insufficient":
                    bot.send_message(chat_id, f"💎 موجودی کافی نیست.\nهزینه: {result['cost']} الماس | موجودی: {result['balance']} الماس")
                else:
                    bot.send_message(chat_id, "گروه هنوز ثبت نشده است؛ ابتدا ربات باید در گروه فعال شود.")
            else:
                log_action(uid, "diamond_subscription_redeemed", f"group={chat_id} months={months} cost={result['cost']}")
                bot.send_message(
                    chat_id,
                    f"💎 اشتراک با موفقیت تمدید شد.\nپلن: {months} ماه / {result['days']} روز\n"
                    f"هزینه: {result['cost']} الماس\nموجودی باقی‌مانده: {result['balance']} الماس"
                )
        except Exception:
            log.exception("VIP diamond purchase callback failed")
            bot.send_message(chat_id, "⚠️ خرید الماسی انجام نشد؛ کمی بعد دوباره تلاش کن.")
        return True

    section = data.split(":", 1)[1]

    # Back pops one page from this chat's persisted navigation history.
    history = _load_panel_history(chat_id)
    if section == "back":
        section = history.pop() if history else "home"
        _save_panel_history(chat_id, history)
    elif section == "home":
        _clear_panel_history(chat_id)
    elif stored_section and stored_section != section:
        # Moving from a selected group to its list is parent navigation.
        if stored_section.startswith("pickgroup:") and section == "groups":
            if history:
                history.pop()
            _save_panel_history(chat_id, history)
        else:
            if not history or history[-1] != stored_section:
                history.append(stored_section)
            _save_panel_history(chat_id, history)

    def show(body, keyboard=None, parse_mode=None):
        # All panel navigation happens in the original root message.
        # This avoids a second message, scrolling/jumping, and send/delete flicker.
        if section == "home":
            body = PUBLIC_PANEL_TEXT
            keyboard = PANEL_INLINE_KEYBOARD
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
    elif section == "assistant":
        ai_status = "🟢 پاسخ‌گوی هوشمند عمومی آماده اتصال است." if AI_API_KEY else "🟡 پاسخ‌گوی داخلی فعال است؛ برای پاسخ عمومی باید AI_API_KEY در Environment هاست تنظیم شود."
        show(
            "🧠 <b>مرکز دستیار MASIH GUARD</b>\n━━━━━━━━━━━━━━━━━━\n"
            + ai_status + "\n"
            "در گفت‌وگوی خصوصی هر پیام متنی را بفرست؛ در گروه با «ربات ...»، @Masihgardbot یا ریپلای به پیام ربات صدایش کن.\n"
            "دانش داخلی ربات برای راهنما و فرمان‌ها بدون کلید کار می‌کند؛ پرسش‌های عمومی از سرویس AI_API_KEY پاسخ می‌گیرند.\n"
            "دستیار فقط راهنمایی می‌کند؛ عملیات مدیریتی را موتور ربات و پس از بررسی دسترسی انجام می‌دهد."
        , PANEL_BACK_KEYBOARD, "HTML")
    elif section == "ai_global":
        ai_status = "🟢 سرویس هوش مصنوعی عمومی پیکربندی شده است." if AI_API_KEY else "🟡 موتور داخلی فعال است؛ پاسخ عمومی پیشرفته پس از تنظیم AI_API_KEY فعال می‌شود."
        show(
            "𖤐 <b>MASIH AI — GLOBAL INTELLIGENCE</b>\\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━\\n"
            + ai_status + "\\n"
            "این بخش به‌صورت افزوده کنار تمام گزینه‌های قبلی قرار گرفته است؛ منوها و قابلیت‌های قبلی حذف یا جابه‌جا نشده‌اند.\\n\\n"
            "<b>قابلیت‌های دستیار:</b>\\n"
            "▫️ گفت‌وگوی فارسی و چندزبانه و پاسخ به پرسش‌های عمومی\\n"
            "▫️ کمک برنامه‌نویسی، توضیح و اصلاح کد\\n"
            "▫️ ترجمه، خلاصه‌سازی و بازنویسی متن\\n"
            "▫️ راهنمای امکانات و فرمان‌های MASIH GUARD\\n"
            "▫️ راهنمایی تنظیمات گروه و تحلیل گزارش‌ها\\n"
            "▫️ آماده توسعه اتصال امن به سرویس‌های آمار و اطلاعات\\n\\n"
            "<b>نحوه صدا زدن:</b> در پیوی پیام بده؛ در گروه با «ربات ...»، منشن ربات یا ریپلای به پیامش.\\n"
            "<b>امنیت:</b> اجرای فرمان مدیریتی همچنان تابع مجوزهای واقعی ربات است؛ دستیار به‌تنهایی مجوز اضافه نمی‌کند.\\n"
            "<b>نکته:</b> قیمت‌های مالی فقط پس از اتصال منبع معتبر و تاریخ ساخت حساب فقط در صورت ارائه API رسمی نمایش داده می‌شود."
        , PANEL_BACK_KEYBOARD, "HTML")
    elif section == "global_center":
        rows = [
            [{"text": "📊 آمار و تحلیل", "callback_data": "mg:global_stats"},
             {"text": "🏆 رتبه‌بندی اعضا", "callback_data": "mg:global_rank"}],
            [{"text": "🎁 دعوت دوستان", "callback_data": "mg:global_invite"},
             {"text": "📊 بازار جهانی و ایران", "callback_data": "mg:global_prices"}],
            [{"text": "🧠 حافظه هوشمند روشن/خاموش", "callback_data": "mg:global_memory"}],
        ]
        if is_operator:
            rows.append([{"text": "👑 سلامت و فرماندهی مرکزی", "callback_data": "mg:global_runtime"}])
        rows.append([{"text": "↩️ بازگشت", "callback_data": "mg:back"}])
        show(
            "🌐 <b>مرکز هوشمند جهانی MASIH GUARD</b>\n━━━━━━━━━━━━━━━━━━━━\n"
            "📊 تحلیل فعالیت و رتبه‌بندی بر پایه داده‌های ثبت‌شده\n"
            "🎁 کد دعوت یک‌بارمصرف؛ پاداش ۳۰روزه برای دعوت معتبر کاربر تازه‌وارد\n"
            "📊 رمزارزها، TON، طلا و ارز ایران با تغییر ۲۴ساعته و زمان منبع\n"
            "🧠 حافظه گفتگو با رضایت و به‌صورت پیش‌فرض خاموش\n"
            "🛡️ امتیاز ریسک فقط هشدار تحلیلی است و جایگزین فیلترهای فعلی نمی‌شود.",
            {"inline_keyboard": rows}, "HTML",
        )
    elif section == "global_stats":
        stats = global_stats(chat_id)
        show(
            "📊 <b>آمار هوشمند این گفتگو</b>\n━━━━━━━━━━━━━━━━━━━━\n"
            f"👥 کاربران ثبت‌شده: <b>{stats['users']}</b>\n"
            f"💬 پیام‌های ثبت‌شده: <b>{stats['messages']}</b>\n"
            f"🟢 کاربران فعال در ۷ روز: <b>{stats['active']}</b>\n"
            f"⭐ امتیاز فعالیت: <b>{stats['points']}</b>\n"
            f"⚠️ پروفایل‌های نیازمند بررسی: <b>{stats['flagged']}</b>\n"
            "ℹ️ آمار از زمان نصب این افزونه جمع‌آوری می‌شود و معادل فهرست کامل اعضای بله نیست.",
            PANEL_BACK_KEYBOARD, "HTML",
        )
    elif section == "global_rank":
        rank_rows = leaderboard(chat_id, 10)
        lines = ["🏆 <b>رتبه‌بندی فعالیت این گفتگو</b>", "━━━━━━━━━━━━━━━━━━━━"]
        if not rank_rows:
            lines.append("هنوز داده‌ای برای رتبه‌بندی ثبت نشده است.")
        for index, row in enumerate(rank_rows, 1):
            lines.append(
                f"{index}. شناسه <code>{html.escape(str(row['user_id']))}</code> — "
                f"⭐ {int(row['points'])} امتیاز | 💬 {int(row['message_count'])} پیام"
            )
        lines.append("امتیاز روزانه سقف دارد و پیام‌های تکراری/پرتعداد امتیاز نمی‌گیرند.")
        show("\n".join(lines), PANEL_BACK_KEYBOARD, "HTML")
    elif section == "global_invite":
        try:
            code = create_referral_code(uid)
            show(
                "🎁 <b>دعوت دوستان MASIH GUARD</b>\n━━━━━━━━━━━━━━━━━━━━\n"
                f"کد اختصاصی شما: <code>{html.escape(code)}</code>\n"
                f"دوست تازه‌وارد باید در شروع خصوصی ربات بنویسد: <code>/start {html.escape(code)}</code>\n"
                "پس از تأیید دعوت معتبر، ۳۰ روز اعتبار و ۵۰ الماس به دعوت‌کننده افزوده می‌شود.\n"
                "هر کاربر فقط یک‌بار قابل ثبت است؛ دعوت خودتان یا حساب‌های قدیمی پذیرفته نمی‌شود.",
                PANEL_BACK_KEYBOARD, "HTML",
            )
        except Exception:
            log.exception("Referral code creation failed")
            show("⚠️ ساخت کد دعوت انجام نشد. کمی بعد دوباره تلاش کن.")
    elif section in ("global_prices", "global_prices_refresh", "market_toggle"):
        if chat.get("type") not in ("group", "supergroup"):
            show("🔒 <b>مرکز بازار مخصوص گروه‌های دارای اشتراک VIP است.</b>\nاین بخش را از پنل داخل همان گروه باز کن.")
            return True
        if not is_owner and not group_vip_active(chat_id):
            show("🔒 <b>مرکز بازار VIP است.</b>\nبرای مشاهده قیمت‌ها، تازه‌سازی و پاسخ خودکار بازار، گروه باید اشتراک پولی فعال داشته باشد. از فروشگاه VIP اشتراک تهیه کنید.")
            return True
        if section == "market_toggle":
            if chat.get("type") in ("group", "supergroup") and is_group_admin(bot, chat_id, uid) is not True and not is_owner:
                show("⛔ فقط مدیر تأییدشده همین گروه می‌تواند پاسخ خودکار بازار را تغییر دهد.")
                return True
            enabled = toggle_market_enabled(chat_id)
            log_action(uid, "market_auto_reply_toggle", f"chat={chat_id} enabled={enabled}")
        try:
            snapshot = market_snapshot(force=(section == "global_prices_refresh"))
            body = format_market_message(snapshot)
        except Exception:
            log.exception("Market feed unavailable")
            body = "⚠️ دریافت قیمت‌ها از منابع بازار فعلاً انجام نشد. داده ساختگی نمایش داده نمی‌شود."
        enabled = market_enabled(chat_id)
        keyboard = {"inline_keyboard": [
            [{"text": "🔄 تازه‌سازی قیمت‌ها", "callback_data": "mg:global_prices_refresh"}],
            [{"text": ("🟢 پاسخ خودکار بازار: روشن" if enabled else "⚪ پاسخ خودکار بازار: خاموش"),
              "callback_data": "mg:market_toggle"}],
            [{"text": "↩️ بازگشت", "callback_data": "mg:back"}],
        ]}
        show(body, keyboard, "HTML")
    elif section == "global_memory":
        enabled = toggle_ai_memory(chat_id)
        show(
            "🧠 <b>حافظه گفتگو</b>\n━━━━━━━━━━━━━━━━━━━━\n"
            + ("🟢 حافظه روشن شد." if enabled else "⚪ حافظه خاموش شد.")
            + "\nفقط پیام‌هایی که مستقیماً به دستیار فرستاده می‌شوند ذخیره می‌شوند؛ "
              "در گروه نیز فقط پیام‌های خطاب‌شده به ربات. این تنظیم با زدن همین دکمه قابل تغییر است.",
            PANEL_BACK_KEYBOARD, "HTML",
        )
    elif section == "global_runtime":
        if not is_operator:
            show("⛔ این گزارش فقط برای مالک و مدیران مجاز است.")
        else:
            metrics = runtime_snapshot()
            show(
                "👑 <b>فرماندهی و سلامت سرویس</b>\n━━━━━━━━━━━━━━━━━━━━\n"
                f"🚀 شروع سرویس: <code>{html.escape(str(metrics.get('started_at') or 'نامشخص'))}</code>\n"
                f"🔄 آخرین polling: <code>{html.escape(str(metrics.get('last_poll_at') or 'نامشخص'))}</code>\n"
                f"📨 به‌روزرسانی‌های پردازش‌شده: <b>{int(metrics.get('updates') or 0)}</b>\n"
                f"⚠️ خطاهای ثبت‌شده: <b>{int(metrics.get('errors') or 0)}</b>\n"
                f"جزئیات آخرین خطا: <code>{html.escape(str(metrics.get('last_error') or 'بدون خطای ثبت‌شده')[:240])}</code>\n"
                "ℹ️ این گزارش سلامت polling را نشان می‌دهد؛ تضمین uptime وابسته به هاست و شبکه است.",
                PANEL_BACK_KEYBOARD, "HTML",
            )
    elif section == "enterprise":
        if not is_owner:
            show("⛔ مرکز فرماندهی سراسری فقط در اختیار سازنده اصلی است.")
        else:
            metrics = enterprise_snapshot()
            rows = [
                [{"text": "📊 نمای کلی سازمانی", "callback_data": "mg:enterprise_overview"}],
                [{"text": "🚨 رخدادهای عملیاتی", "callback_data": "mg:enterprise_incidents"},
                 {"text": "🧾 ممیزی و رویدادها", "callback_data": "mg:enterprise_audit"}],
                [{"text": "🧩 کاتالوگ ۵۰ قابلیت", "callback_data": "mg:enterprise_catalog"}],
                [{"text": "↩️ بازگشت", "callback_data": "mg:back"}],
            ]
            show(
                "🏛️ <b>MASIH GUARD | GLOBAL ENTERPRISE COMMAND</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                f"🏢 سازمان‌های ثبت‌شده: <b>{metrics['tenants']}</b>\n"
                f"🚨 رخدادهای باز: <b>{metrics['incidents_open']}</b>\n"
                f"⏳ درخواست‌های تأیید: <b>{metrics['approvals']}</b>\n"
                f"📥 وظایف صف: <b>{metrics['queue_pending']}</b>\n"
                f"📡 رویدادهای ثبت‌شده: <b>{metrics['events']}</b>\n"
                "این مرکز به دیتابیس سازمانی متصل است؛ داده‌ای که ثبت نشده باشد به‌صورت ساختگی نمایش داده نمی‌شود.",
                {"inline_keyboard": rows}, "HTML",
            )
    elif section == "enterprise_overview":
        if not is_owner:
            show("⛔ دسترسی فقط برای سازنده اصلی مجاز است.")
        else:
            metrics = enterprise_snapshot()
            show(
                "📊 <b>گزارش زنده هسته سازمانی</b>\n━━━━━━━━━━━━━━━━━━━━\n"
                f"🏢 سازمان‌ها: <b>{metrics['tenants']}</b>\n"
                f"🚨 رخدادهای حل‌نشده: <b>{metrics['incidents_open']}</b>\n"
                f"⏳ تأییدهای در انتظار: <b>{metrics['approvals']}</b>\n"
                f"📥 وظایف در صف/درحال اجرا: <b>{metrics['queue_pending']}</b>\n"
                f"📡 رویدادهای ممیزی‌شده: <b>{metrics['events']}</b>\n"
                f"🧾 رکوردهای ممیزی: <b>{metrics['audit']}</b>\n"
                "ℹ️ صفر بودن شمارنده به معنی خطا نیست؛ یعنی هنوز داده‌ای برای آن بخش ثبت نشده است.",
                PANEL_BACK_KEYBOARD, "HTML",
            )
    elif section == "enterprise_incidents":
        if not is_owner:
            show("⛔ دسترسی فقط برای سازنده اصلی مجاز است.")
        else:
            rows = list_incidents(limit=12)
            lines = ["🚨 <b>مرکز رخدادهای سازمانی</b>", "━━━━━━━━━━━━━━━━━━━━"]
            if not rows:
                lines.append("هنوز رخداد عملیاتی ثبت نشده است.")
            for item in rows:
                lines.append(
                    f"#{int(item['id'])} | <b>{html.escape(str(item['severity']))}</b> | "
                    f"{html.escape(str(item['status']))}\n"
                    f"{html.escape(str(item['title'])[:100])}\n"
                    f"<code>{html.escape(str(item['created_at'])[:19])}</code>"
                )
            show("\n".join(lines), PANEL_BACK_KEYBOARD, "HTML")
    elif section == "enterprise_audit":
        if not is_owner:
            show("⛔ دسترسی فقط برای سازنده اصلی مجاز است.")
        else:
            rows = list_audit(limit=12)
            lines = ["🧾 <b>دفتر ممیزی سازمانی</b>", "━━━━━━━━━━━━━━━━━━━━"]
            if not rows:
                lines.append("هنوز رویدادی در هسته سازمانی ثبت نشده است.")
            for item in rows:
                lines.append(
                    f"#{int(item['id'])} | <b>{html.escape(str(item['action_key']))}</b>\n"
                    f"بازیگر: <code>{html.escape(str(item['actor_id']))}</code>\n"
                    f"{html.escape(str(item['detail'])[:100])} | {html.escape(str(item['created_at'])[:19])}"
                )
            show("\n".join(lines), PANEL_BACK_KEYBOARD, "HTML")
    elif section == "enterprise_catalog":
        if not is_owner:
            show("⛔ دسترسی فقط برای سازنده اصلی مجاز است.")
        else:
            catalog = feature_catalog()
            areas = {}
            for item in catalog:
                areas[item["area"]] = areas.get(item["area"], 0) + 1
            labels = {
                "command": "مرکز فرماندهی",
                "customers": "مدیریت مشتریان",
                "intelligence": "تحلیل هوشمند",
                "infrastructure": "زیرساخت و صف",
                "integrations": "API و یکپارچه‌سازی",
                "global_special": "۱۰ قابلیت ویژه GLOBAL",
            }
            lines = ["🧩 <b>کاتالوگ ۵۰ قابلیت سازمانی</b>", "━━━━━━━━━━━━━━━━━━━━"]
            lines.extend(f"▫️ {labels.get(key,key)}: <b>{count}</b> قابلیت" for key,count in areas.items())
            lines.append("ثبت در کاتالوگ به معنی فعال‌بودن کامل نیست؛ وضعیت هر ماژول باید پس از اتصال سرویس و تست انتها‌به‌انتها تأیید شود.")
            show("\n".join(lines), PANEL_BACK_KEYBOARD, "HTML")
    elif section == "moderation":
        show(
            "محافظ محتوای گروه\n━━━━━━━━━━━━━━━━━━\n"
            "فیلتر متن و کپشن نامناسب، توهین و تبلیغات\n"
            "ضدتکرار پیام یکسان از همان کاربر در بازه ۲۰ ثانیه\n"
            "ضدفلود بیش از ۸ پیام در ۶ ثانیه از یک کاربر\n"
            "بررسی عکس و نمونه‌فریم ویدئو با کلید هوش مصنوعی و مدل بینایی\n"
            "برای حذف پیام، ربات باید مجوز حذف پیام داشته باشد. بررسی تصویری بدون AI_API_KEY فعال نیست."
        )
    elif section == "mafia":
        show(
            "مرکز بازی مافیا\n━━━━━━━━━━━━━━━━━━\n"
            "در گروه بنویس: «شروع مافیا» یا /mafia\n"
            "ظرفیت‌های ۶، ۸ و ۱۰ نفره، نقش خصوصی، شب، روز و رأی‌گیری\n"
            "شروع اتاق فقط برای مالک، مدیر ربات یا مدیر تأییدشده همان گروه مجاز است. "
            "بازیکنان برای دریافت نقش خصوصی باید قبلاً پیوی ربات را با /start فعال کرده باشند."
        )
    elif section == "commands":
        show(HELP, PANEL_BACK_KEYBOARD, "HTML")
    elif section == "plans":
        vip_keyboard = {"inline_keyboard": [
            [{"text": "👑 VIP یک‌ماهه | ۳۰٬۰۰۰ تومان", "callback_data": "mg:vipcash:1"}],
            [{"text": "💠 VIP دوماهه | ۶۰٬۰۰۰ تومان", "callback_data": "mg:vipcash:2"}],
            [{"text": "💎 VIP سه‌ماهه | ۹۰٬۰۰۰ تومان", "callback_data": "mg:vipcash:3"}],
            [{"text": "💎 خرید الماسی | ۱ ماه / ۴۰۰", "callback_data": "mg:vipdiamond:1"},
             {"text": "۳ ماه / ۸۰۰", "callback_data": "mg:vipdiamond:3"}],
            [{"text": "۱۲ ماه / ۲۶۰۰ الماس", "callback_data": "mg:vipdiamond:12"}],
            [{"text": "✉️ پیوی سازنده", "url": CREATOR_PROFILE}],
            [{"text": "↩️ بازگشت به صفحه قبل", "callback_data": "mg:back"}],
        ]}
        show(
            "𖤐 <b>MASIH GUARD | VIP ELITE</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "💎 <b>مرکز اشتراک و ارتقای گروه</b>\n"
            "پلن موردنظر را انتخاب کن؛ دکمه‌ها مستقیماً درخواست خرید یا تمدید را اجرا می‌کنند.\n\n"
            "<b>👑 اشتراک نقدی VIP</b>\n"
            "▪️ ۳۰ روز — ۳۰٬۰۰۰ تومان\n"
            "▪️ ۶۰ روز — ۶۰٬۰۰۰ تومان\n"
            "▪️ ۹۰ روز — ۹۰٬۰۰۰ تومان\n"
            "پرداخت فقط با هماهنگی خصوصی سازنده انجام می‌شود؛ فعال‌سازی پس از بررسی و تأیید دستی مالک است.\n\n"
            "<b>💠 اشتراک با MASIH DIAMOND</b>\n"
            "▪️ ۱ ماه: ۴۰۰ الماس | ۳ ماه: ۸۰۰ الماس\n"
            "▪️ ۱۲ ماه: ۲۶۰۰ الماس\n"
            "از ۱ تا ۱۲ ماه قابل خرید است؛ هر ماه اضافه ۲۰۰ الماس به هزینه افزوده می‌شود.\n\n"
            "برای خرید، پنل را داخل گروه موردنظر باز کن و مدیر تأییدشده باش. موجودی الماس در حساب کاربری نمایش داده می‌شود.\n"
            "『 Masih Hackring 』",
            vip_keyboard, "HTML",
        )
    elif section == "account":
        active, until = access_status(uid)
        until_text = until.astimezone(TIMEZONE).strftime("%Y/%m/%d %H:%M") if until else "ثبت نشده"
        diamonds = diamond_balance(DB_PATH, uid)
        body = (
            f"<b>حساب کاربری</b>\nوضعیت: <b>{'فعال' if active else 'غیرفعال/پایان‌یافته'}</b>"
            f"\nاعتبار تا: <b>{until_text}</b>\n💎 موجودی MASIH DIAMOND: <b>{diamonds}</b>"
            f"\nشناسه: <code>{html.escape(str(uid))}</code>\nبرای دریافت جایزه روزانه: /daily"
        )
        show(body, PANEL_BACK_KEYBOARD, "HTML")
    elif section == "games":
        from games import games_menu, games_keyboard
        rows = games_keyboard()[:-1] + extended_games_keyboard()[:-1] + PANEL_BACK_KEYBOARD["inline_keyboard"]
        show(games_menu() + "\n\n" + extended_games_menu(), {"inline_keyboard": rows}, "HTML")
    elif section == "advanced_games":
        show(extended_games_menu(), {"inline_keyboard": extended_games_keyboard()}, "HTML")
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
    elif section == "group":
        body = (
            "<b>🛡️ مرکز مدیریت گروه</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<b>محافظت و کنترل اعضا</b>\n"
            "• قفل لینک، تبلیغات، توهین و محتوای نامناسب از بخش محافظ محتوای گروه\n"
            "• سکوت، رفع سکوت، بن و اخراج با ریپلای روی پیام عضو\n"
            "• پین و برداشتن پین پیام با ریپلای\n"
            "\n<b>ابزارهای تکمیلی اعضا</b>\n"
            "• خوشامدگویی و خداحافظی خودکار\n"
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
                show("✅ فال تصویری با موفقیت در گروه ارسال شد.", PANEL_BACK_KEYBOARD)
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
                [{"text": "💎 مدیریت و ارسال الماس", "callback_data": "mg:owner_diamonds"}],
                [{"text": "فهرست مدیران", "callback_data": "mg:owner_admins"}],
                [{"text": "آمار کاربران و گروه‌ها", "callback_data": "mg:owner_stats"}],
                [{"text": "راهنمای افزودن و حذف مدیر", "callback_data": "mg:owner_admin_help"}],
                [{"text": "مدیریت اشتراک کاربران و گروه‌ها", "callback_data": "mg:owner_access"}],
                [{"text": "بازگشت به صفحه قبل", "callback_data": "mg:back"}],
            ]}
            show(body, owner_keys, "HTML")
    elif section == "owner_diamonds":
        if not is_owner:
            show("این بخش فقط برای مالک اصلی ربات است.")
        else:
            show(
                "💎 <b>MASIH DIAMOND | مرکز توزیع مالک</b>\n━━━━━━━━━━━━━━━━━━\n"
                "ارسال هر تعداد الماس دلخواه به یک کاربر:\n"
                "<code>/diamonds USER_ID AMOUNT [REASON]</code>\n"
                "نمونه: <code>/diamonds 123456 250 هدیه ویژه</code>\n\n"
                "هر هدیه در دفترکل ثبت می‌شود. مقدار باید عدد مثبت باشد؛ برداشت نقدی و شرط‌بندی با الماس وجود ندارد."
            , PANEL_BACK_KEYBOARD, "HTML")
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
            now_iso = datetime.now(timezone.utc).isoformat()
            day_ago = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
            with connect() as db:
                users_count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                active_users = db.execute(
                    "SELECT COUNT(*) FROM users WHERE blocked=0 AND COALESCE(access_until,trial_ends_at)>?",
                    (now_iso,),
                ).fetchone()[0]
                trial_users = db.execute("SELECT COUNT(*) FROM users WHERE trial_used=1").fetchone()[0]
                groups_count = db.execute("SELECT COUNT(*) FROM groups").fetchone()[0]
                active_groups = db.execute(
                    "SELECT COUNT(*) FROM groups WHERE COALESCE(access_until,trial_ends_at)>?",
                    (now_iso,),
                ).fetchone()[0]
                admins_count = db.execute("SELECT COUNT(*) FROM bot_admins").fetchone()[0]
                recent_actions = db.execute(
                    "SELECT COUNT(*) FROM audit_logs WHERE created_at>=?", (day_ago,)
                ).fetchone()[0]
                billing_exists = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='vip_orders'"
                ).fetchone() is not None
                paid_orders = pending_orders = 0
                if billing_exists:
                    paid_orders = db.execute(
                        "SELECT COUNT(*) FROM vip_orders WHERE status='paid'"
                    ).fetchone()[0]
                    pending_orders = db.execute(
                        "SELECT COUNT(*) FROM vip_orders WHERE status='pending'"
                    ).fetchone()[0]
            show(
                "📊 <b>گزارش جامع سامانه</b>\n━━━━━━━━━━━━━━━━━━\n"
                f"👤 کاربران ثبت‌شده: <b>{users_count}</b>\n"
                f"🟢 کاربران دارای اعتبار: <b>{active_users}</b>\n"
                f"🎟️ کاربران دارای سابقه دوره رایگان: <b>{trial_users}</b>\n"
                f"👥 گروه‌های ثبت‌شده: <b>{groups_count}</b>\n"
                f"🟢 گروه‌های دارای اعتبار: <b>{active_groups}</b>\n"
                f"🛡️ مدیران ربات: <b>{admins_count}</b>\n"
                f"🧾 عملیات ثبت‌شده در ۲۴ ساعت اخیر: <b>{recent_actions}</b>\n"
                f"💳 پرداخت‌های تأییدشده: <b>{paid_orders}</b>\n"
                f"⏳ پرداخت‌های در انتظار: <b>{pending_orders}</b>\n\n"
                "این گزارش از پایگاه داده محاسبه شده و آمار نمایشی نیست.",
                {"inline_keyboard": [
                    [{"text": "🔄 به‌روزرسانی آمار", "callback_data": "mg:owner_stats"}],
                    [{"text": "↩️ بازگشت", "callback_data": "mg:back"}],
                ]},
                "HTML",
            )
    elif section == "owner_access":
        if not is_owner:
            show("این بخش فقط برای مالک اصلی است.")
        else:
            show(
                "مدیریت اعتبار و اشتراک\n━━━━━━━━━━━━━━━━━━\n"
                "تمدید اعتبار کاربر: «تمدید کاربر USER_ID DAYS»\n"
                "تمدید اعتبار گروه: «تمدید گروه GROUP_ID DAYS»\n"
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

def send_admin_welcome(bot, user_id, first_name=""):
    """Send a private Persian appointment greeting; caller handles delivery fallback."""
    display_name = html.escape(str(first_name or "").strip()[:80] or "مدیر ارجمند")
    welcome = (
        "𖤐 <b>به جمع مدیران MASIH GUARD خوش آمدید</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"جناب/سرکار <b>{display_name}</b>،\n"
        "با تصمیم مالک اصلی، دسترسی مدیریت ربات برای حساب شما فعال شد.\n\n"
        "👑 <b>جایگاه:</b> مدیر ربات\n"
        f"🆔 <b>شناسه کاربری:</b> <code>{html.escape(str(user_id))}</code>\n"
        "🛡 <b>مسئولیت:</b> استفاده مسئولانه از ابزارهای مدیریتی و رعایت حقوق کاربران\n\n"
        "برای مشاهده راهنما، ربات را باز کنید و «راهنما» را بفرستید.\n"
        "『 Masih Hackring 』"
    )
    try:
        bot.send_message(user_id, welcome, parse_mode="HTML")
        return True
    except Exception:
        log.info("Could not deliver private bot-admin welcome to user %s", user_id, exc_info=True)
        return False


def send_calendar(bot, chat_id):
    caption = format_today()
    try:
        bot.send_photo(chat_id, observance_image_url(), caption=caption, parse_mode="HTML")
    except Exception as exc:
        log.warning("Calendar image could not be sent: %s", exc)
        bot.send_message(chat_id, caption, parse_mode="HTML")


def ask_ai(question, chat_id=None, user_id=None):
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
                "messages": ([{"role": "system", "content": prompt}]
                    + (get_ai_context(chat_id, 8) if chat_id is not None else [])
                    + [{"role": "user", "content": question[:5000]}]),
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
        formatted = "🧠 <b>دستیار هوشمند MASIH GUARD</b>\n━━━━━━━━━━━━━━━━━━\n" + html.escape(answer[:3800])
        if chat_id is not None and user_id is not None:
            try:
                save_ai_exchange(chat_id, user_id, question, answer)
            except Exception:
                log.exception("Could not save opted-in AI conversation memory")
        return formatted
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

    text = (message.get("text") or "").strip()
    lowered = normalize(text)
    sender_username = str(sender.get("username") or sender.get("user_name") or "").lstrip("@").casefold()
    is_owner = bool((OWNER_ID and str(uid) == str(OWNER_ID)) or (OWNER_USERNAME and sender_username == OWNER_USERNAME))
    # Persian-first aliases for common account and utility commands.
    if lowered in {"راهنما", "راهنمای ربات", "دستورها", "دستورات"}:
        text = "/help"
    elif lowered in {"شناسه من", "شناسه کاربری", "آیدی من"}:
        text = "/myid"
    elif lowered in {"وضعیت من", "وضعیت حساب", "اعتبار من"}:
        text = "/status"
    elif lowered in {"تقویم", "تاریخ امروز", "تاریخ"}:
        text = "/calendar"
    elif lowered in {"پینگ", "ربات فعالی", "بررسی ربات"}:
        text = "/ping"
    elif lowered in {"آمار ربات", "آمار سامانه"}:
        text = "/owner_stats"
    elif lowered.startswith("تمدید کاربر"):
        parts = text.split(maxsplit=2)
        text = "/grant " + (parts[2] if len(parts) > 2 else "")
    elif lowered.startswith("تمدید گروه"):
        parts = text.split(maxsplit=2)
        text = "/grant_group " + (parts[2] if len(parts) > 2 else "")
    lowered = normalize(text)
    upsert_user(uid, sender.get("username", ""), sender.get("first_name", ""))
    if chat.get("type") in ("group", "supergroup"):
        try:
            register_group(message)
        except Exception:
            log.exception("Could not register observed group for the group picker")
    record_new_members(message)
    try:
        record_group_activity(bot, message)
    except Exception:
        log.exception("Group activity/welcome handler failed")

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

    try:
        record_global_message(chat_id, uid, text)
    except Exception:
        log.exception("Global activity/risk metrics failed; existing message handling continues")

    if chat.get("type") in ("group", "supergroup") and lowered in {
        "حافظه گروه روشن", "حافظه گروه خاموش", "حافظه گروه وضعیت"
    }:
        if is_group_admin(bot, chat_id, uid) is not True:
            bot.send_message(chat_id, "⛔ فقط مدیر تأییدشده همین گروه می‌تواند تنظیم حافظه را تغییر دهد.")
        elif lowered == "حافظه گروه وضعیت":
            bot.send_message(chat_id, "🧠 حافظه گروه: " + ("روشن" if ai_memory_enabled(chat_id) else "خاموش"))
        else:
            wanted = lowered.endswith("روشن")
            current = ai_memory_enabled(chat_id)
            if current != wanted:
                toggle_ai_memory(chat_id)
            bot.send_message(chat_id, "🧠 حافظه گروه اکنون " + ("روشن" if wanted else "خاموش") + " شد. فقط گفتگوهای خطاب‌شده به ربات ذخیره می‌شوند.")
        return

    if text.startswith("/buydiamonds"):
        if chat.get("type") not in ("group", "supergroup"):
            bot.send_message(chat_id, "برای خرید اشتراک گروه با الماس، فرمان را داخل همان گروه اجرا کن: /buydiamonds 1")
            return
        group_admin = is_group_admin(bot, chat_id, uid)
        if not (is_owner or group_admin is True):
            bot.send_message(chat_id, "⛔ فقط مالک یا مدیر تأییدشده همین گروه می‌تواند اشتراک بخرد.")
            return
        parts = text.split()
        if len(parts) != 2 or not parts[1].isdigit() or not 1 <= int(parts[1]) <= 12:
            bot.send_message(chat_id, "فرمت: /buydiamonds 1 تا /buydiamonds 12")
            return
        try:
            result = redeem_group_subscription(DB_PATH, uid, chat_id, int(parts[1]))
            if not result["ok"]:
                if result["reason"] == "insufficient":
                    bot.send_message(chat_id, f"💎 الماس کافی نیست. هزینه: {result['cost']}، موجودی: {result['balance']}")
                else:
                    bot.send_message(chat_id, "گروه هنوز در سامانه ثبت نشده است؛ ابتدا ربات باید در گروه فعال شود.")
            else:
                log_action(uid, "diamond_subscription_redeemed", f"group={chat_id} months={parts[1]} cost={result['cost']}")
                bot.send_message(chat_id, f"✅ اشتراک گروه با موفقیت {result['days']} روز تمدید شد.\nهزینه: {result['cost']} الماس\nموجودی باقی‌مانده: {result['balance']} الماس")
        except Exception:
            log.exception("Diamond subscription redemption failed")
            bot.send_message(chat_id, "⚠️ خرید با الماس انجام نشد؛ کمی بعد دوباره تلاش کن.")
        return

    if text.startswith("/buy"):
        if chat.get("type") not in ("group", "supergroup"):
            bot.send_message(chat_id, "برای درخواست اشتراک گروه، فرمان را داخل همان گروه اجرا کن: /buy 1")
            return
        group_admin = is_group_admin(bot, chat_id, uid)
        if not (is_owner or group_admin is True):
            bot.send_message(chat_id, "⛔ فقط مالک یا مدیر تأییدشده همین گروه می‌تواند درخواست اشتراک ثبت کند.")
            return
        parts = text.split()
        if len(parts) != 2 or not parts[1].isdigit() or int(parts[1]) not in OWNER_PAYMENT_PLANS:
            bot.send_message(chat_id, "طرح‌ها: /buy 1 (۳۰ روز، ۳۰٬۰۰۰ تومان)، /buy 2 (۶۰ روز، ۶۰٬۰۰۰ تومان)، /buy 3 (۹۰ روز، ۹۰٬۰۰۰ تومان)")
            return
        if not OWNER_ID:
            bot.send_message(chat_id, "⚠️ شناسه عددی سازنده در تنظیمات ربات ثبت نشده؛ فعلاً درخواست پرداخت ممکن نیست.")
            return
        months = int(parts[1])
        plan = OWNER_PAYMENT_PLANS[months]
        request_id = None
        try:
            request_id = create_owner_payment_request(DB_PATH, uid, chat_id, months)
            owner_text = (
                "💳 <b>درخواست جدید اشتراک MASIH GUARD</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                f"شماره درخواست: <code>#{request_id}</code>\n"
                f"کاربر درخواست‌دهنده: <code>{html.escape(str(uid))}</code>\n"
                f"گروه: <code>{html.escape(str(chat_id))}</code>\n"
                f"مدت: <b>{months} ماه ({plan['days']} روز)</b>\n"
                f"مبلغ اعلام‌شده: <b>{plan['amount_toman']:,} تومان</b>\n"
                "برای تأیید پس از بررسی پرداخت: <code>/approve_payment " + str(request_id) + "</code>\n"
                "برای رد درخواست: <code>/reject_payment " + str(request_id) + "</code>"
            )
            bot.send_message(OWNER_ID, owner_text, parse_mode="HTML")
        except Exception:
            log.exception("Could not create or deliver owner payment request")
            if request_id is not None:
                try:
                    cancel_undelivered_request(DB_PATH, request_id)
                except Exception:
                    log.exception("Could not mark undelivered owner payment request")
            bot.send_message(chat_id, "⚠️ درخواست به پیوی سازنده ارسال نشد. از طریق پیوی @masih_Hack هماهنگ کن.")
            return

        log_action(uid, "owner_payment_request_created", f"request={request_id} group={chat_id} months={months} amount={plan['amount_toman']}")
        try:
            bot.send_message(
                chat_id,
                f"✅ درخواست اشتراک #{request_id} برای سازنده ارسال شد.\n"
                f"مدت: {months} ماه | مبلغ: {plan['amount_toman']:,} تومان\n"
                "هماهنگی و پرداخت فقط در گفت‌وگوی خصوصی با سازنده انجام می‌شود. "
                "پس از بررسی پرداخت، سازنده اشتراک را دستی فعال می‌کند.\n"
                "هیچ لینک پرداخت یا درگاه خودکاری در ربات وجود ندارد."
            )
        except Exception:
            log.exception("Buyer notification failed after owner received payment request")
        return

    if text.startswith("/approve_payment") or text.startswith("/reject_payment"):
        if chat.get("type") != "private" or str(uid) != str(OWNER_ID):
            bot.send_message(chat_id, "⛔ این فرمان فقط در پیوی و فقط برای مالک اصلی فعال است.")
            return
        parts = text.split(maxsplit=1)
        if len(parts) != 2 or not parts[1].isdigit():
            bot.send_message(chat_id, "فرمت: /approve_payment ID یا /reject_payment ID")
            return
        request_id = int(parts[1])
        request = get_owner_payment_request(DB_PATH, request_id)
        if not request or request["status"] != "pending":
            bot.send_message(chat_id, "درخواست پیدا نشد یا قبلاً بررسی شده است.")
            return
        if text.startswith("/approve_payment"):
            try:
                approved = approve_owner_payment_and_extend(DB_PATH, request_id, uid)
                if not approved:
                    bot.send_message(chat_id, "این درخواست پیدا نشد یا قبلاً بررسی شده است؛ تمدید دوباره انجام نشد.")
                    return
                until = datetime.fromisoformat(approved["access_until"])
                log_action(uid, "owner_payment_request_approved", f"request={request_id} group={approved['group_id']} days={approved['days']}")
                bot.send_message(chat_id, f"✅ درخواست #{request_id} تأیید شد؛ اشتراک گروه تا {until.strftime('%Y-%m-%d %H:%M UTC')} فعال شد.")
                try:
                    bot.send_message(approved["user_id"], f"✅ پرداخت اشتراک گروه شما توسط سازنده تأیید شد. درخواست #{request_id}؛ مدت {approved['plan_months']} ماه.")
                except Exception:
                    log.info("Could not notify buyer about approved subscription request")
            except Exception:
                log.exception("Manual subscription activation failed")
                bot.send_message(chat_id, "⚠️ فعال‌سازی انجام نشد؛ گروه باید ابتدا در ربات ثبت شده باشد.")
        else:
            changed = decide_owner_payment_request(DB_PATH, request_id, uid, "rejected", "رد دستی مالک")
            if changed:
                log_action(uid, "owner_payment_request_rejected", f"request={request_id}")
                bot.send_message(chat_id, f"درخواست #{request_id} رد شد.")
                try:
                    bot.send_message(request["user_id"], f"درخواست اشتراک #{request_id} تأیید نشد. برای پیگیری با سازنده در پیوی هماهنگ کن.")
                except Exception:
                    log.info("Could not notify buyer about rejected subscription request")
            else:
                bot.send_message(chat_id, "این درخواست قبلاً بررسی شده است.")
        return

    if text.startswith("/daily") or lowered in {"الماس روزانه", "جایزه روزانه"}:
        result = claim_daily(DB_PATH, uid)
        if result["claimed"]:
            bot.send_message(chat_id, f"💎 ۵ الماس روزانه دریافت کردی. موجودی فعلی: {result['balance']} الماس")
        else:
            hours = result.get("seconds_remaining", 0) // 3600
            minutes = (result.get("seconds_remaining", 0) % 3600) // 60
            bot.send_message(chat_id, f"⏳ جایزه روزانه قبلاً دریافت شده؛ حدود {hours} ساعت و {minutes} دقیقه دیگر برگرد. موجودی: {result['balance']} الماس")
        return

    if text.startswith("/diamonds") and is_owner:
        parts = text.split(maxsplit=3)
        if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
            bot.send_message(chat_id, "فرمت: /diamonds USER_ID AMOUNT [REASON]")
            return
        reason = parts[3] if len(parts) > 3 else "هدیه مالک"
        try:
            result = send_owner_gift(DB_PATH, uid, parts[1], int(parts[2]), reason)
            log_action(uid, "owner_diamond_gift", f"to={parts[1]} amount={int(parts[2])} reason={reason[:100]}")
            bot.send_message(chat_id, f"✅ {int(parts[2])} الماس برای کاربر {parts[1]} ثبت شد. موجودی جدید: {result['balance']}")
            try:
                bot.send_message(parts[1], f"🎁 مالک ربات برایت {int(parts[2])} الماس هدیه فرستاد. دلیل: {html.escape(reason)}")
            except Exception:
                log.info("Diamond gift notification could not be delivered")
        except Exception as exc:
            log.exception("Owner diamond gift failed")
            bot.send_message(chat_id, "⚠️ ارسال الماس انجام نشد؛ مقدار و شناسه را بررسی کن.")
        return

    if text.startswith("/start"):
        first_start_reward = claim_first_start(DB_PATH, uid)
        referral_notice = ""
        start_parts = text.split(maxsplit=1)
        if len(start_parts) == 2:
            referral_code = start_parts[1].strip()
            if referral_code.casefold().startswith("ref_"):
                referral_code = referral_code[4:]
            try:
                referral_result = redeem_referral(uid, referral_code)
                if referral_result.get("ok"):
                    diamond_result = reward_referral(DB_PATH, referral_result["referrer_id"], uid)
                    referral_notice = "\n🎁 دعوت شما ثبت شد؛ ۳۰ روز اعتبار و ۵۰ الماس به دعوت‌کننده افزوده شد."
                    try:
                        bot.send_message(referral_result["referrer_id"], f"🎉 دعوت معتبر ثبت شد؛ ۳۰ روز اعتبار و ۵۰ الماس دریافت کردی. موجودی الماس: {diamond_result['balance']}")
                    except Exception:
                        log.info("Referral inviter notification could not be delivered")
            except Exception:
                log.exception("Referral redemption failed; continuing normal /start flow")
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
        start_access_text = (
            f"اعتبار تا: <b>{until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}</b>\n\n"
            if until else "دسترسی مالک اصلی: <b>فعال</b>\n\n"
        )
        bot.send_message(
            chat_id,
            f"سلام! به <b>{html.escape(BOT_DISPLAY_NAME)}</b> خوش آمدی.\n"
            + start_access_text
            + "برای دیدن امکانات، دکمه «پنل» پایین صفحه را بزن." + referral_notice
            + ("\n💎 ۵۰ الماس هدیه اولین ورود به حساب شما اضافه شد." if first_start_reward["claimed"] else ""),
            parse_mode="HTML",
            reply_markup=PUBLIC_PANEL_KEYBOARD,
        )
        log_action(uid, "start", "trial/access checked")
        return

    if text.startswith("/help"):
        bot.send_message(chat_id, HELP, parse_mode="HTML", reply_markup=PUBLIC_PANEL_KEYBOARD)
        return

    if lowered in {"پنل", "پنل ربات", "🛡 پنل ربات", "منو", "منوی ربات", "menu", "bot"}:
        send_public_panel(bot, chat_id, uid)
        return

    is_operator = is_owner or is_bot_admin(uid)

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
            if is_bot_admin(target_id):
                bot.send_message(
                    chat_id,
                    f"ℹ️ شناسه <code>{html.escape(target_id)}</code> از قبل در فهرست مدیران ربات ثبت شده است.",
                    parse_mode="HTML",
                )
                return
            add_bot_admin(target_id, uid)
            log_action(uid, "add_bot_admin", target_id)
            delivered = send_admin_welcome(
                bot,
                target_id,
                replied_user.get("first_name") or replied_user.get("name") or "",
            )
            confirmation = (
                f"👑 مدیر جدید با شناسه <code>{html.escape(target_id)}</code> با موفقیت منصوب شد."
            )
            if delivered:
                confirmation += "\n✉️ پیام تبریک خصوصی برای مدیر جدید ارسال شد."
            else:
                confirmation += "\n⚠️ پیام خصوصی ارسال نشد؛ کاربر باید ابتدا پیوی ربات را باز کند و «شروع» را بزند."
            bot.send_message(chat_id, confirmation, parse_mode="HTML")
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
        send_public_panel(bot, chat_id, uid)
        return

    if text.startswith("/ping"):
        bot.send_message(chat_id, "🟢 MASIH GUARD فعال است و پیام را دریافت می‌کند.")
        return

    if text.startswith("/grant_group ") and is_owner:
        parts = text.split()
        if len(parts) == 3 and parts[1].lstrip("-").isdigit() and parts[2].isdigit():
            try:
                until = grant_group_access(parts[1], int(parts[2]))
                log_action(uid, "grant_group_access", f"{parts[1]} +{parts[2]} days")
                bot.send_message(chat_id, f"✅ اشتراک گروه تمدید شد تا {until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}")
            except Exception as exc:
                bot.send_message(chat_id, "⚠️ گروه هنوز در دیتابیس ثبت نشده است. ابتدا ربات باید در آن گروه یک فرمان را دریافت کند.")
        else:
            bot.send_message(chat_id, "فرمت صحیح: /grant_group GROUP_ID DAYS")
        return

    if text.startswith("/owner_stats") and is_operator:
        with connect() as db:
            count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        bot.send_message(chat_id, f"👑 تعداد کاربران ثبت‌شده: <b>{count}</b>", parse_mode="HTML")
        return

    if text.startswith("/grant ") and is_owner:
        parts = text.split()
        if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
            until = grant_access(parts[1], int(parts[2]))
            log_action(uid, "grant_access", f"{parts[1]} +{parts[2]} days")
            bot.send_message(
                chat_id,
                f"✅ دسترسی تمدید شد تا {until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}",
            )
        else:
            bot.send_message(chat_id, "فرمت صحیح: /grant USER_ID DAYS")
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
        if text.casefold() in {"بازی", "بازی ها", "بازی‌ها", "گیم"} or text.startswith("/games") or text.startswith("/game"):
            if not ensure_group_trial(bot, message):
                return
            from games import games_menu, games_keyboard
            rows = games_keyboard()[:-1] + extended_games_keyboard()[:-1] + [PANEL_BACK_KEYBOARD["inline_keyboard"][0]]
            bot.send_message(chat_id, games_menu() + "\n\n" + extended_games_menu(),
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

    # Market answers are limited to detected quote requests and throttled per chat.
    try:
        market_query = detect_market_query(text)
        if market_query["requested"] and chat.get("type") in ("group", "supergroup") and market_enabled(chat_id):
            if not is_owner and not group_vip_active(chat_id):
                if allow_market_reply(chat_id, cooldown=3600):
                    bot.send_message(chat_id, "🔒 پاسخ خودکار قیمت‌ها و تابلوی بازار از امکانات VIP است. برای فعال‌سازی، مدیر گروه می‌تواند از فروشگاه VIP اشتراک تهیه کند.")
                return
            if not allow_market_reply(chat_id):
                return
            market_data = market_snapshot()
            answer = format_market_message(
                market_data,
                selected=(market_query["crypto"] or None),
                include_gold=market_query["gold"],
                include_dollar=market_query["dollar"],
            )
            bot.send_message(chat_id, answer, parse_mode="HTML")
            log_action(uid, "market_auto_reply", text[:120])
            return
    except Exception:
        log.exception("Automatic market response failed safely")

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
        rows = games_keyboard()[:-1] + extended_games_keyboard()[:-1] + [PANEL_BACK_KEYBOARD["inline_keyboard"][0]]
        bot.send_message(chat_id, games_menu() + "\n\n" + extended_games_menu(), parse_mode="HTML",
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

    # Route ordinary private text and explicitly addressed group messages to the
    # bot's own assistant. Commands and moderation/game handlers above keep priority.
    if (active or is_owner) and text and not text.startswith("/"):
        assistant_question = extract_addressed_text(message, BALE_BOT_USERNAME.lstrip("@"))
        if assistant_question:
            try:
                assistant_reply = ask_ai(assistant_question, chat_id=chat_id, user_id=uid)
                bot.send_message(chat_id, assistant_reply, parse_mode="HTML")
                log_action(uid, "assistant_reply", assistant_question[:160])
            except Exception:
                log.exception("Assistant routing failed")
                bot.send_message(chat_id, "⚠️ دستیار فعلاً نتوانست پاسخ را ارسال کند. کمی بعد دوباره امتحان کن.")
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
    try:
        init_global_features_db()
    except Exception:
        log.exception("Could not initialize additive GLOBAL feature tables")
    try:
        init_market_db()
    except Exception:
        log.exception("Could not initialize additive market data tables")
    try:
        init_platform_db()
    except Exception:
        log.exception("Could not initialize additive GLOBAL platform tables")
    try:
        init_enterprise_db()
    except Exception:
        log.exception("Could not initialize additive enterprise control-plane tables")
    try:
        init_owner_payments_db(DB_PATH)
    except Exception:
        log.exception("Could not initialize owner private-payment request tables")
    try:
        init_diamond_db(DB_PATH)
    except Exception:
        log.exception("Could not initialize additive MASIH DIAMOND wallet tables")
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
            try:
                record_runtime_poll(len(updates))
            except Exception:
                log.exception("Could not update runtime metrics")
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
        except KeyboardInterrupt:
            SHUTDOWN_REQUESTED = True
        except Exception as exc:
            safe_error = str(exc).replace(TOKEN, "[REDACTED]") if TOKEN else str(exc)
            HEALTH_STATE["last_error"] = safe_error[:300]
            try:
                record_runtime_error(safe_error[:300])
            except Exception:
                log.exception("Could not persist runtime error metric")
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