"""Offline, rule-based conversation replies for MASIH GUARD.

This module is the bot's own deterministic responder. It does not call an AI
provider and works without AI_API_KEY.
"""
import re
from assistant_service import local_answer
from smart_text_service import intent_of, normalize_user_text, text_response

BOT_NAME = "MASIH GUARD"


def extract_addressed_text(message, bot_username="Masihgardbot"):
    """Return text only when a group member addresses the bot.

    In private chats, all non-empty text is eligible. In groups, the bot only
    answers explicit mentions, name prefixes, or replies to its own messages.
    """
    message = message or {}
    text = str(message.get("text") or message.get("caption") or "").strip()
    if not text:
        return None

    chat = message.get("chat") or {}
    if chat.get("type") == "private":
        lowered_private = text.casefold()
        if lowered_private in {"ربات", "bot", "masih", "مسیح"}:
            return "سلام"
        for prefix in ("ربات", "مسیح", "masih hackring", "masih", "bot"):
            if lowered_private.startswith(prefix + " ") or lowered_private.startswith(prefix + "،"):
                text = text[len(prefix):].lstrip(" ،:؛-")
                break
        return text or "سلام"

    if chat.get("type") not in ("group", "supergroup"):
        return None

    reply = message.get("reply_to_message") or message.get("reply_to") or {}
    reply_sender = reply.get("from") or reply.get("from_user") or reply.get("sender") or {}
    replied_to_bot = (
        str(reply_sender.get("username") or reply_sender.get("user_name") or "")
        .lstrip("@").casefold() == bot_username.lstrip("@").casefold()
    )

    mention = "@" + bot_username.lstrip("@")
    lowered = text.casefold()
    if mention.casefold() in lowered:
        text = re.sub(re.escape(mention), "", text, flags=re.IGNORECASE).strip()
    else:
        prefixes = ("ربات", "مسیح", "masih hackring", "masih", "bot")
        matched = False
        for prefix in prefixes:
            if lowered == prefix or lowered.startswith(prefix + " ") or lowered.startswith(prefix + "،"):
                text = text[len(prefix):].lstrip(" ،:؛-")
                matched = True
                break
        if not matched and not replied_to_bot:
            return None

    return text or "سلام"


def _reply_for_text(question):
    """Create a deterministic Persian reply without invoking the AI assistant."""
    raw = str(question or "").strip()
    q = normalize_user_text(raw)
    intent = intent_of(raw)
    smart_reply = text_response(intent)
    if smart_reply:
        return smart_reply
    if intent == "help":
        return local_answer("راهنمای فرمان‌ها")
    if intent == "moderation":
        return local_answer("مدیریت قفل‌ها و لینک گروه")
    if not q:
        return "سلام! چه کمکی از دست MASIH GUARD برمی‌آید؟"

    if ("دستیار" in q or "هوش مصنوعی" in q or "هوش" in q) and any(
        x in q for x in ("فعال نیست", "غیرفعال", "روشن نیست", "کار نمی‌کند", "کار نمیکند")
    ):
        return (
            "درست است؛ بخش دستیار هوش مصنوعی هنوز فعال نشده است. "
            "اما خود ربات MASIH GUARD پاسخ‌گوی داخلی دارد و بدون دستیار هم به فرمان‌ها و پرسش‌های شناخته‌شده جواب می‌دهد."
        )
    if any(x in q for x in ("سلام", "درود", "صبح بخیر", "عصر بخیر", "شب بخیر")):
        return "سلام! 👋 من خود ربات MASIH GUARD هستم و آماده پاسخ‌گویی به فرمان‌ها و پرسش‌های مربوط به امکانات رباتم."
    if any(x in q for x in ("اشتراک", "تمدید", "دوره رایگان", "اعتبار")):
        return local_answer(raw) or "برای دیدن اعتبار، فرمان «وضعیت من» را بفرست؛ برای آغاز کار نیز «شروع» را ارسال کن."
    if any(x in q for x in ("خوبی", "چه خبر", "چطوری")):
        return "ممنون، فعالم و آماده‌ام! 🟢 اگر درباره امکانات یا مدیریت گروه سؤالی داری بپرس."
    if any(x in q for x in ("ممنون", "مرسی", "سپاس", "تشکر")):
        return "خواهش می‌کنم 🌟 هر زمان کمکی درباره امکانات ربات خواستی، پیام بده."
    if any(x in q for x in ("فعالی", "آنلاینی", "جواب میدی", "جواب می دهی", "کار میکنی")):
        return "🟢 بله، ربات آماده پاسخ‌گویی است. برای آزمایش اتصال، فرمان «بررسی ربات» را بفرست."
    if any(x in q for x in ("چه کسی ساخت", "سازنده", "مالک ربات", "خالق")):
        return local_answer("سازنده ربات")
    if any(x in q for x in ("قابلیت", "امکانات", "چه کار", "چه کاری", "معرفی")):
        return local_answer("قابلیت‌های ربات")
    if any(x in q for x in ("راهنما", "دستور", "فرمان", "چطور استفاده")):
        return local_answer("راهنمای فرمان‌ها")
    if any(x in q for x in ("افزودن به گروه", "اضافه کردن به گروه", "ربات را به گروه")):
        return (
            "برای افزودن ربات، صفحه رسمی «@Masihgardbot» را در بله باز کن، "
            "از منوی آن، گزینه «افزودن به گروه» را انتخاب کن و سپس در گروه، مجوزهای لازم را به ربات بده. "
            "ربات نمی‌تواند بدون تأیید خودت به گروه وارد شود."
        )
    if any(x in q for x in ("دستیار", "هوش مصنوعی", "هوش")):
        return (
            "من پاسخ‌گوی داخلی خود ربات هستم؛ بخش دستیار هوش مصنوعی فعلاً فعال نیست. "
            "با این حال می‌توانم درباره فرمان‌ها، پنل، مدیریت گروه، بازی‌ها، کانال و تنظیمات ثبت‌شده راهنمایی بدهم."
        )

    known = local_answer(raw)
    if known:
        return known

    excerpt = raw[:180]
    return (
        "پیامت دریافت شد. 🤖 من موتور پاسخ‌گوی داخلی MASIH GUARD هستم؛ "
        "پاسخ‌هایم فعلاً بر اساس اطلاعات و قابلیت‌های ثبت‌شده خود ربات است و از دستیار هوش مصنوعی استفاده نمی‌کنم.\n"
        "برای اینکه دقیق راهنمایی‌ات کنم، سؤال را مشخص‌تر بپرس یا درباره «فرمان‌ها»، «مدیریت گروه»، "
        "«بازی‌ها»، «کانال» یا «اشتراک» سؤال کن."
    )



def reply_for_text(question, owner=False):
    """Return a native reply; address the configured owner with the requested suffix."""
    answer = _reply_for_text(question)
    if owner and answer and not answer.rstrip().endswith("سازنده جون"):
        return answer.rstrip() + "\n\nسازنده جون"
    return answer
