"""Smart Persian text normalization and explainable intent detection.

This module is deterministic and offline. It classifies requests without
pretending to be a generative AI model or claiming an action was performed.
"""
import re
import unicodedata

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_CHAR_MAP = str.maketrans({"ي":"ی", "ى":"ی", "ك":"ک", "ۀ":"ه", "ة":"ه"})
_ZERO_WIDTH = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_SPACE = re.compile(r"\s+")
_PUNCT = re.compile(r"[!?؟،؛,:.]+")
_COMMON_FORMS = (
    (re.compile(r"نمی\s+شه"), "نمیشه"),
    (re.compile(r"نمیتونم"), "نمی‌توانم"),
    (re.compile(r"میخوام"), "می‌خواهم"),
    (re.compile(r"میخام"), "می‌خواهم"),
    (re.compile(r"چجوری"), "چگونه"),
    (re.compile(r"رباتم"), "ربات"),
)


def normalize_user_text(value):
    """Normalize Persian/Arabic spelling, digits, invisible marks and spacing."""
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = _ZERO_WIDTH.sub("", text).translate(_DIGITS).translate(_CHAR_MAP)
    text = text.replace("ـ", "")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = _SPACE.sub(" ", text).strip().casefold()
    for pattern, replacement in _COMMON_FORMS:
        text = pattern.sub(replacement, text)
    return text


def _contains(text, phrases):
    """Match normalized phrases without treating empty phrases as matches."""
    return any(phrase and phrase in text for phrase in phrases)


def intent_of(value):
    """Return a small, explainable intent label or None when uncertain."""
    text = normalize_user_text(value)
    compact = _SPACE.sub(" ", _PUNCT.sub(" ", text)).strip()
    if not compact:
        return None

    # Specific operational intents must win over broad words such as "help".
    if _contains(compact, ("اشتراک", "تمدید", "اعتبار", "دوره رایگان")):
        return "subscription"
    if _contains(compact, ("آمار", "امار", "وضعیت گروه", "تعداد اعضا", "آمار اعضا")):
        return "group_stats"
    if _contains(compact, ("گزارش روزانه", "گزارش گروه", "گزارش مدیریتی", "گزارش امروز")):
        return "reports"
    if _contains(compact, ("تنظیمات گروه", "تنظیمات پنل", "پیکربندی گروه")):
        return "group_settings"
    if _contains(compact, ("پنل مدیریت", "پنل ادمین", "پنل مدیر", "باز کردن پنل")):
        return "admin_panel"
    if _contains(compact, ("خطا", "ارور", "باگ", "کار نمی‌کند", "کار نمیکند", "مشکل دارم")):
        return "troubleshooting"
    if _contains(compact, ("مافیا", "بنگ", "حکم", "تورنمنت", "بازی گروهی", "بازی")):
        return "games"
    if _contains(compact, ("قفل", "لینک", "ضد لینک", "فیلتر گروه", "اخطار", "ضد اسپم")):
        return "moderation"
    if _contains(compact, ("قابلیت جدید", "امکان جدید", "پیشنهاد قابلیت", "اضافه کن", "اضافه کنید")):
        return "feature_request"
    if _contains(compact, ("هوش مصنوعی", "دستیار", "هوش")):
        return "ai"
    if _contains(compact, ("سلام", "درود", "صبح بخیر", "عصر بخیر", "شب بخیر")):
        return "greeting"
    if _contains(compact, ("ممنون", "مرسی", "سپاس", "تشکر", "دمت گرم")):
        return "thanks"
    if _contains(compact, ("خوبی", "چه خبر", "چگونه ای", "چگونه هستی", "حالت چطوره")):
        return "wellbeing"
    if _contains(compact, ("فعالی", "آنلاینی", "جواب میدی", "بررسی ربات", "ربات کار میکنی")):
        return "status"
    if _contains(compact, ("راهنما", "دستور", "فرمان", "چگونه استفاده", "کمک", "راه بنداز", "راه اندازی")) or "چگونه" in compact:
        return "help"
    if _contains(compact, ("قابلیت", "امکانات", "چه کار", "معرفی ربات")):
        return "features"
    if _contains(compact, ("سازنده", "خالق", "مالک ربات")):
        return "creator"
    return None


def text_response(intent):
    """Short replies for supported conversational intents only."""
    replies = {
        "greeting": "سلام! 👋 به MASIH GUARD خوش آمدی. چه کاری می‌توانم برایت انجام بدهم؟",
        "thanks": "خواهش می‌کنم 🌟 اگر درباره امکانات یا فرمان‌های MASIH GUARD کمکی خواستی، بپرس.",
        "wellbeing": "فعالم و آماده پاسخ‌گویی‌ام 🟢 اگر موضوعی درباره ربات داری، بگو تا راهنمایی‌ات کنم.",
        "status": "برای بررسی پاسخ‌گویی ربات، فرمان «بررسی ربات» را ارسال کن؛ نتیجه همان لحظه از وضعیت واقعی اتصال گزارش می‌شود.",
    }
    return replies.get(intent)
