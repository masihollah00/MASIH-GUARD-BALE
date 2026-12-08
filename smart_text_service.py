"""Smart Persian text normalization and lightweight intent detection.

This is deterministic and offline: it improves routing and wording without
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
    (re.compile(r"\bنمی\s+شه\b"), "نمیشه"),
    (re.compile(r"\bنمیتونم\b"), "نمی‌توانم"),
    (re.compile(r"\bمیخوام\b"), "می‌خواهم"),
    (re.compile(r"\bمیخام\b"), "می‌خواهم"),
    (re.compile(r"\bچطوری\b"), "چگونه"),
    (re.compile(r"\bچجوری\b"), "چگونه"),
    (re.compile(r"\bرباتم\b"), "ربات"),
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

def intent_of(value):
    """Return a small, explainable intent label or None when uncertain."""
    text = normalize_user_text(value)
    compact = _PUNCT.sub(" ", text)
    compact = _SPACE.sub(" ", compact).strip()
    if not compact:
        return None
    if any(x in compact for x in ("سلام", "درود", "صبح بخیر", "عصر بخیر", "شب بخیر")):
        return "greeting"
    if any(x in compact for x in ("ممنون", "مرسی", "سپاس", "تشکر", "دمت گرم")):
        return "thanks"
    if any(x in compact for x in ("خوبی", "چه خبر", "چگونه ای", "چگونه هستی", "حالت چطوره")):
        return "wellbeing"
    if any(x in compact for x in ("فعالی", "آنلاینی", "جواب میدی", "بررسی ربات", "ربات کار میکنی")):
        return "status"
    if any(x in compact for x in ("راهنما", "دستور", "فرمان", "چگونه استفاده", "کمک")) or "چگونه" in compact:
        return "help"
    if any(x in compact for x in ("قابلیت", "امکانات", "چه کار", "معرفی ربات")):
        return "features"
    if any(x in compact for x in ("هوش مصنوعی", "دستیار", "هوش")):
        return "ai"
    if any(x in compact for x in ("اشتراک", "تمدید", "اعتبار", "دوره رایگان")):
        return "subscription"
    if any(x in compact for x in ("سازنده", "خالق", "مالک ربات")):
        return "creator"
    if any(x in compact for x in ("قفل", "لینک", "ضد لینک", "فیلتر گروه")):
        return "moderation"
    if any(x in compact for x in ("بازی", "مافیا", "بنگ", "حکم", "کلن", "تورنمنت")):
        return "games"
    return None

def text_response(intent):
    """Short, brand-safe replies for conversational intents."""
    replies = {
        "greeting": "سلام! 👋 به MASIH GUARD خوش آمدی. چه کاری می‌توانم برایت انجام بدهم؟",
        "thanks": "خواهش می‌کنم 🌟 اگر درباره امکانات یا فرمان‌های MASIH GUARD کمکی خواستی، بپرس.",
        "wellbeing": "فعالم و آماده پاسخ‌گویی‌ام 🟢 اگر موضوعی درباره ربات داری، بگو تا راهنمایی‌ات کنم.",
        "status": "برای بررسی پاسخ‌گویی ربات، فرمان «بررسی ربات» را ارسال کن؛ نتیجه همان لحظه از وضعیت واقعی اتصال گزارش می‌شود.",
    }
    return replies.get(intent)
