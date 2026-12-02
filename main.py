"""MASIH GUARD BALE — independent Bale bot polling entry point."""
import logging
import time
import requests
import html
import os

from bale_api import BaleClient
from calendar_service import format_today, observance_image_url
from config import (
    TOKEN, OWNER_ID, POLL_TIMEOUT, TIMEZONE,
    AI_API_KEY, AI_BASE_URL, AI_MODEL,
)
from fortune_service import create_fortune_card
from database import (
    init_db, upsert_user, start_trial_once, access_status,
    grant_access, grant_group_access, log_action, connect,
)
from mafia_engine import (
    init_mafia_db, handle_callback as handle_mafia_callback,
    handle_message as handle_mafia_message, tick as mafia_tick,
)
from moderation_service import handle_group_message, handle_private_font_message, ensure_group_trial

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
log = logging.getLogger("masih-guard-bale")

BRAND = "『 Masih Hackring 』"
CREATOR_ID = "@masih_Hack"
CREATOR_PROFILE = "https://t.me/masih_Hack"
HELP = """🛡 <b>MASIH GUARD BALE</b>
<code>『 Masih Hackring 』</code>
━━━━━━━━━━━━━━━━━━
⚡ <b>مرکز فرماندهی و راهنمای ربات</b>

<b>📌 دستورات عمومی</b>
▫️ <code>/start</code> — شروع و فعال‌سازی دسترسی آزمایشی
▫️ <code>/help</code> — نمایش همین راهنمای کامل
▫️ <code>/status</code> — وضعیت و تاریخ پایان اعتبار
▫️ <code>/calendar</code> — تقویم شمسی، قمری، میلادی و مناسبت‌ها
▫️ <code>/date</code> — نمایش تاریخ و ساعت امروز
▫️ <code>/ping</code> — بررسی پاسخ‌گویی ربات\n▫️ <code>سکوت ۱۰</code> — سکوت عضو با ریپلای، به مدت ۱۰ دقیقه\n▫️ <code>بن</code> یا <code>اخراج</code> — روی پیام عضو ریپلای کن\n▫️ <code>لینک</code> — دریافت لینک دعوت همین گروه\n▫️ <code>فونت مسیح</code> — دریافت ۲۰۰ سبک فونت قابل کپی\n▫️ <code>/mafia</code> — ساخت اتاق مافیای آنلاین در گروه\n▫️ <code>/games</code> یا «بازی» — نمایش فهرست بازی‌ها\n▫️ نوشتن کلمه <b>فال</b> — دریافت کارت تصویری فال

<b>🧠 دستیار هوشمند</b>
▫️ در پیام خود کلمه «هوش» یا «دستیار» را بنویسید.
▫️ سپس سؤال یا درخواستتان را همان‌جا مطرح کنید.
▫️ دستیار برای پاسخ‌گویی عمومی و راهنمایی متنی طراحی شده است.
▫️ پاسخ هوشمند به تنظیم بودن کلید سرویس AI وابسته است.

<b>👑 دستورات مالک</b>
▫️ <code>/panel</code> — راهنمای پنل مالک
▫️ <code>/owner_stats</code> — آمار کاربران ثبت‌شده
▫️ <code>/grant USER_ID DAYS</code> — تمدید دسترسی کاربر\n▫️ <code>/grant_group GROUP_ID DAYS</code> — تمدید اشتراک یک گروه
━━━━━━━━━━━━━━━━━━
<b>🎟️ سیستم دسترسی</b>
▫️ هر گروه یک دوره آزمایشی رایگان ۳۰روزهٔ مستقل دارد.\n▫️ اعتبار گروه به اعضا وابسته نیست و با خروج و ورود کاربران از نو شروع نمی‌شود.\n▫️ دورهٔ آزمایشی خصوصی کاربران نیز مستقل از اشتراک گروه است.
▫️ خروج و ورود دوباره، دوره آزمایشی تازه ایجاد نمی‌کند.
▫️ تمدید دسترسی فقط توسط مالک انجام می‌شود.

<b>🧩 امکانات فعال در نسخه فعلی</b>
▫️ ثبت کاربران و نگهداری اطلاعات دسترسی\n▫️ سکوت زمان‌دار، بن و اخراج با ریپلای توسط مدیران تأییدشده\n▫️ لینک دعوت گروه با درخواست مدیر\n▫️ ۲۰۰ سبک متن قابل کپی برای اسم یا متن دلخواه
▫️ ذخیره‌سازی پایدار اطلاعات در پایگاه داده SQLite
▫️ ثبت رویدادهای مهم در گزارش داخلی
▫️ تقویم چندگانه و تصویر مناسبت‌های ماه
▫️ دستیار هوشمند در صورت تنظیم بودن سرویس AI

<b>🚧 نکته مهم</b>
امکانات مدیریتی گروه و قابلیت‌های پیشرفته‌ای که هنوز به این نسخه منتقل نشده‌اند، در این راهنما به‌عنوان قابلیت فعال معرفی نمی‌شوند. این فهرست فقط وضعیت واقعی نسخه فعلی را نشان می‌دهد.
━━━━━━━━━━━━━━━━━━
<code>『 Masih Hackring 』</code> | <b>GLOBAL GUARD</b>\n👤 سازنده: <a href="https://t.me/masih_Hack">@masih_Hack</a>"""


def send_calendar(bot, chat_id):
    caption = format_today()
    try:
        bot.send_photo(chat_id, observance_image_url(), caption=caption, parse_mode="HTML")
    except Exception as exc:
        log.warning("Calendar image could not be sent: %s", exc)
        bot.send_message(chat_id, caption, parse_mode="HTML")


def ask_ai(question):
    if not AI_API_KEY:
        return (
            "🧠 <b>دستیار هوشمند</b>\n"
            "سرویس هوش مصنوعی هنوز به کلید دسترسی متصل نشده است. "
            "مالک ربات باید همان متغیر <code>AI_API_KEY</code> که در ربات تلگرام استفاده می‌شود را در متغیرهای محیطی هاست تنظیم کند."
        )
    prompt = (
        "تو دستیار فارسی ربات MASIH GUARD BALE هستی. "
        "با فارسی روان، محترمانه، دقیق و خلاصه پاسخ بده. "
        "اگر درخواست مبهم است یک سؤال روشن‌کننده بپرس. "
        "هرگز ادعا نکن قابلیتی در ربات فعال است مگر اینکه در اطلاعات داده‌شده آمده باشد. "
        "درخواست‌های خطرناک یا غیرقانونی را راهنمایی عملی نکن."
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

    text = (message.get("text") or "").strip()
    lowered = text.casefold()
    upsert_user(uid, sender.get("username", ""), sender.get("first_name", ""))

    if text.startswith("/start"):
        active, until = access_status(uid)
        if not active:
            active, until = start_trial_once(uid)
        if not active:
            bot.send_message(
                chat_id,
                "⛔ دوره رایگان ۳۰روزه شما قبلاً استفاده شده یا پایان یافته است. "
                "برای تمدید با مالک ربات تماس بگیرید.",
            )
            return
        bot.send_message(
            chat_id,
            f"سلام! به <b>MASIH GUARD BALE</b> خوش آمدی.\n"
            f"اعتبار تا: <b>{until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}</b>\n\n{HELP}",
            parse_mode="HTML",
        )
        log_action(uid, "start", "trial/access checked")
        return

    if text.startswith("/help"):
        bot.send_message(chat_id, HELP, parse_mode="HTML")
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
        if not OWNER_ID or int(uid) != OWNER_ID:
            bot.send_message(chat_id, "این بخش مخصوص مالک ربات است.")
            return
        bot.send_message(
            chat_id,
            "👑 <b>پنل مالک</b>\n"
            "/owner_stats — آمار کاربران\n"
            "/grant USER_ID DAYS — تمدید دسترسی\n"
            "/help — راهنمای کامل دستورات",
            parse_mode="HTML",
        )
        return

    if text.startswith("/grant_group ") and OWNER_ID and int(uid) == OWNER_ID:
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

    if text.startswith("/owner_stats") and OWNER_ID and int(uid) == OWNER_ID:
        with connect() as db:
            count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        bot.send_message(chat_id, f"👑 تعداد کاربران ثبت‌شده: <b>{count}</b>", parse_mode="HTML")
        return

    if text.startswith("/grant ") and OWNER_ID and int(uid) == OWNER_ID:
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

    if (chat.get("type") in ("group", "supergroup")
            and (text.startswith("/mafia") or text.startswith("/games") or text.startswith("/game")
                 or lowered in {"بازی", "بازی ها", "بازی‌ها", "گیم", "مافیا", "مافیای آنلاین"})):
        if not ensure_group_trial(bot, message):
            return
        if handle_mafia_message(bot, message):
            log_action(uid, "mafia_command", text[:100])
            return
        if text.startswith("/games") or text.startswith("/game") or lowered in {"بازی", "بازی ها", "بازی‌ها", "گیم"}:
            from games import games_menu
            bot.send_message(chat_id, games_menu(), parse_mode="HTML")
            log_action(uid, "open_games_menu", "group game catalogue")
            return

    active, _ = access_status(uid)
    if not active:
        bot.send_message(
            chat_id,
            "⛔ برای استفاده از امکانات، ابتدا /start را بزنید یا اشتراک را تمدید کنید.",
        )
        return

    if handle_private_font_message(bot, message):
        log_action(uid, "font_variants", text[:100])
        return

    if text.startswith("/calendar") or text.startswith("/date"):
        send_calendar(bot, chat_id)
        return

    if text.startswith("/ping"):
        bot.send_message(chat_id, "🟢 ربات فعال است.")
        return

    if handle_mafia_message(bot, message):
        log_action(uid, "mafia_command", text[:100])
        return

    if text.startswith("/games") or text.startswith("/game") or lowered in {"بازی", "بازی ها", "بازی‌ها", "گیم"}:
        from games import games_menu
        bot.send_message(chat_id, games_menu(), parse_mode="HTML")
        log_action(uid, "open_games_menu", "text game catalog")
        return


    # A standalone fortune request returns a designed Persian image card.
    if "فال" in text:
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

    # Mentioning either keyword invokes the assistant, even without a slash command.
    if "هوش" in lowered or "دستیار" in lowered:
        question = text
        for trigger in ("هوش مصنوعی", "هوش", "دستیار"):
            question = question.replace(trigger, "", 1)
        question = question.strip(" ،:؛؟!?")
        if not question:
            question = "خودت را معرفی کن و بگو چه کمک‌هایی می‌توانی ارائه بدهی."
        bot.send_message(chat_id, ask_ai(question), parse_mode="HTML")
        log_action(uid, "ai_assistant", question[:300])
        return

    if text.startswith("/"):
        bot.send_message(chat_id, "این فرمان در نسخه فعلی فعال نیست. برای دیدن فرمان‌های موجود /help را بزنید.")


def main():
    if not TOKEN:
        raise SystemExit(
            "خطا: متغیر محیطی BALE_BOT_TOKEN تنظیم نشده است؛ "
            "توکن را در کد یا GitHub قرار ندهید."
        )
    init_db()
    init_mafia_db()
    bot = BaleClient()
    offset = None
    log.info("MASIH GUARD BALE polling started")
    while True:
        try:
            updates = bot.get_updates(offset=offset, timeout=POLL_TIMEOUT)
            for update in updates:
                offset = int(update.get("update_id", 0)) + 1
                callback = update.get("callback_query")
                if callback:
                    try:
                        handle_mafia_callback(bot, callback)
                    except Exception:
                        log.exception("Mafia callback handler failed")
                message = update.get("message") or update.get("edited_message")
                if message:
                    try:
                        handle_message(bot, message)
                    except Exception:
                        log.exception("Message handler failed")
            try:
                mafia_tick(bot)
            except Exception:
                log.exception("Mafia phase scheduler failed")
        except KeyboardInterrupt:
            break
        except Exception as exc:
            log.exception("Polling error: %s", exc)
            time.sleep(4)


if __name__ == "__main__":
    main()
