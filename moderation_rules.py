"""Configurable Persian group moderation rules for MASIH GUARD BALE."""
import re
import unicodedata

URL_RE = re.compile(r"(?:https?://|www\.|t\.me/|telegram\.me/|bale\.ai/|ble\.ir/)", re.I)
SHORT_URL_RE = re.compile(r"(?:bit\.ly|tinyurl\.com|t\.co|cutt\.ly|is\.gd|rb\.gy|shorturl\.at)/", re.I)
INVITE_RE = re.compile(r"(?:joinchat|\+)[A-Za-z0-9_-]{5,}|(?:t\.me|ble\.ir|bale\.ai)/(?:joinchat/)?\S+", re.I)
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{8,14}\d)(?!\w)")
MENTION_RE = re.compile(r"(?<!\w)@[A-Za-z0-9_]{3,}")
HASHTAG_RE = re.compile(r"(?<!\w)#[\wآ-ی]{2,}")
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF]")
URL_DOMAIN_RE = re.compile(r"(?:https?://)?(?:www\.)?([a-z0-9.-]+\.[a-z]{2,})", re.I)

RULES = {
    "link": {"label":"لینک","aliases":("لینک","لینگ","لینک خارجی","لینک‌ها","لینک ها")},
    "ads": {"label":"تبلیغات","aliases":("تبلیغات","تبلیغ","تبلیغاتی","ادز")},
    "profanity": {"label":"فحش و توهین","aliases":("فحش","توهین","فحاشی","بددهنی")},
    "adult": {"label":"محتوای بزرگسال","aliases":("پورن","محتوای پورن","محتوای بزرگسال","مستهجن","ضد پورن")},
    "duplicate": {"label":"پیام تکراری","aliases":("تکراری","پیام تکراری","تکرار")},
    "flood": {"label":"ارسال انبوه و فلود","aliases":("فلود","ارسال انبوه","اسپم","پیام انبوه")},
    "invite": {"label":"لینک دعوت و جوین","aliases":("لینک دعوت","دعوت گروه","جوین لینک")},
    "shortlink": {"label":"لینک کوتاه‌شده","aliases":("لینک کوتاه","لینک کوتاه شده","shortlink")},
    "scam": {"label":"کلاهبرداری","aliases":("کلاهبرداری","اسکم","فریب مالی")},
    "phishing": {"label":"فیشینگ و سرقت حساب","aliases":("فیشینگ","سرقت حساب","دزدیدن اکانت")},
    "fake_support": {"label":"پشتیبانی جعلی","aliases":("پشتیبانی جعلی","ادمین جعلی","ساپورت جعلی")},
    "referral": {"label":"لینک ارجاع و زیرمجموعه‌گیری","aliases":("رفرال","زیرمجموعه","لینک دعوت تبلیغاتی")},
    "phone_spam": {"label":"ارسال شماره تماس انبوه","aliases":("شماره تماس","شماره تلفن","شماره انبوه")},
    "email_spam": {"label":"ارسال ایمیل","aliases":("ایمیل","ایمیل تبلیغاتی")},
    "mention_spam": {"label":"منشن انبوه","aliases":("منشن","تگ انبوه","تگ کردن")},
    "hashtag_spam": {"label":"هشتگ انبوه","aliases":("هشتگ","هشتگ انبوه")},
    "repeat_chars": {"label":"کشیدن و تکرار حروف","aliases":("حروف تکراری","کشیدن حروف","اسپم حروف")},
    "caps_spam": {"label":"حروف بزرگ انبوه","aliases":("حروف بزرگ","کپس","caps")},
    "emoji_spam": {"label":"ایموجی انبوه","aliases":("ایموجی انبوه","شکلک انبوه")},
    "forward": {"label":"پیام فورواردی","aliases":("فوروارد","پیام فورواردی")},
    "commands": {"label":"ارسال فرمان انبوه","aliases":("فرمان انبوه","دستور انبوه","اسپم دستور")},
    "files": {"label":"فایل مشکوک اجرایی","aliases":("فایل مشکوک","فایل اجرایی","فایل خطرناک")},
    "gambling": {"label":"تبلیغ قمار و شرط‌بندی","aliases":("قمار","شرط بندی","شرط‌بندی")},
    "crypto": {"label":"کلاهبرداری رمزارزی","aliases":("اسکم ارز دیجیتال","کلاهبرداری رمزارز","کریپتو")},
    "giveaway": {"label":"جایزه و قرعه‌کشی جعلی","aliases":("جایزه جعلی","قرعه کشی جعلی","گیواوی")},
    "fake_identity": {"label":"جعل هویت و درخواست رمز","aliases":("جعل هویت","درخواست رمز","سرقت رمز")},
}
DEFAULTS = {key: True for key in RULES}

BAD_WORDS = (
    "احمق", "احمقی", "بی شعور", "بی‌شعور", "عوضی", "کثافت", "حرومزاده",
    "بی ادب", "بی‌ادب", "بی شعوری", "بی‌شعوری", "گمشو", "خفه شو", "گوه", "کسکش",
    "کونی", "کون", "کیر", "کص", "کس", "جنده", "سیکتیر",
    "لاشی", "ریدی", "ریدم", "مادرجنده", "پدرسگ", "حرومی",
    "بی ناموس", "بی‌ناموس", "گایید", "گاییدن", "گاییده",
)

_ZERO_WIDTH_RE = re.compile("[\\u200b-\\u200f\\u202a-\\u202e\\u2060\\ufeff]")
_DIACRITICS_RE = re.compile("[\\u064b-\\u065f\\u0670]")
_PROFANITY_CHAR_MAP = str.maketrans({
    "ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه",
    "أ": "ا", "إ": "ا", "آ": "ا",
})


def _profanity_text(value):
    value = unicodedata.normalize("NFKC", str(value or "")).translate(_PROFANITY_CHAR_MAP).casefold()
    value = _ZERO_WIDTH_RE.sub("", value)
    value = _DIACRITICS_RE.sub("", value).replace("ـ", "")
    return value


def _contains_profanity(value):
    """Detect listed profanity even when letters are split or decorated."""
    value = _profanity_text(value)
    tokens = re.findall(r"[\u0600-\u06ffA-Za-z0-9]+", value)
    targets = {
        re.sub(r"(.)\1+", r"\1", "".join(
            char for char in _profanity_text(word) if char.isalnum()
        ))
        for word in BAD_WORDS
    }
    max_length = max((len(word) for word in targets), default=0)
    for start in range(len(tokens)):
        candidate = ""
        for token in tokens[start:start + max_length]:
            candidate += token
            compact = re.sub(r"(.)\1+", r"\1", candidate)
            if compact in targets:
                return True
            if len(compact) > max_length:
                break
    return False

ADULT_WORDS = ("پورن","porn","xxx","سکسی","سکس","فیلم مستهجن","عکس مستهجن","محتوای بزرگسال","۱۸+","18+","نود","برهنه","لخت","فیلم غیراخلاقی")
AD_WORDS = ("تبلیغ","تبليغ","فروش ویژه","فروش فوری","تبلیغات رایگان","سابسکرایب کنید","فالو کنید","کسب درآمد تضمینی","درآمد میلیونی","کانال من","پیج من","ثبت سفارش","پورسانت ویژه")
SCAM_WORDS = ("سود تضمینی","پولدار شو","برداشت فوری","سرمایه گذاری تضمینی","واریز کن تا برداشت","درآمد تضمینی","بدون ریسک واریز","دو برابر شدن پول")
PHISH_WORDS = ("رمز یکبار مصرف","کد ورودت رو بفرست","کد تاییدت را بفرست","کد تأییدت را بفرست","رمز عبورت را بفرست","بازیابی اکانت با لینک","ورود امن حساب")
SUPPORT_WORDS = ("پشتیبانی رسمی هستم","ادمین رسمی هستم","کد ورود را برای من","کد تایید را ارسال کن","کد تأیید را ارسال کن")
REFERRAL_WORDS = ("زیرمجموعه گیری","زیرمجموعه‌گیری","با لینک من ثبت نام","با لینک من ثبت‌نام","referral","invite friends")
GAMBLING_WORDS = ("شرط بندی","شرط‌بندی","کازینو","casino","پیش بینی پولی","برد قطعی شرط")
CRYPTO_WORDS = ("سود قطعی ارز","سیگنال تضمینی","دو برابر ارز","کیف پول رایگان","ایردراپ تضمینی")
GIVEAWAY_WORDS = ("برنده شدی","جایزه نقدی فوری","برای دریافت جایزه واریز","قرعه کشی برنده شدی","قرعه‌کشی برنده شدی")
FAKE_ID_WORDS = ("رمزت رو بفرست","کد ورودت رو بده","من پشتیبانی هستم رمز","کد تایید را بده")
DANGEROUS_SUFFIXES = (".apk", ".exe", ".scr", ".bat", ".cmd", ".com", ".js", ".vbs", ".msi")

def normalize(value):
    value = str(value or "").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    return value.replace("ي","ی").replace("ك","ک").casefold().strip()

def enabled_flags(settings):
    saved = settings.get("moderation_filters") if isinstance(settings, dict) else None
    saved = saved if isinstance(saved, dict) else {}
    result = dict(DEFAULTS)
    result.update({k: bool(v) for k,v in saved.items() if k in RULES})
    # Profanity protection is mandatory and cannot be disabled by group presets.
    result["profanity"] = True
    # Backward compatibility with the earlier anti-link setting.
    old = settings.get("locks") if isinstance(settings, dict) else {}
    if isinstance(old, dict) and "link" in old and "link" not in saved:
        result["link"] = bool(old["link"])
    return result

def _domain_allowed(domain, allowed_domains):
    domain = str(domain or "").casefold().strip(".")
    for allowed in allowed_domains or ():
        allowed = str(allowed or "").casefold().strip(".")
        if allowed and (domain == allowed or domain.endswith("." + allowed)):
            return True
    return False


def _linked_domains(message, raw):
    values = [raw]
    for field in ("entities", "caption_entities"):
        for entity in message.get(field) or []:
            if isinstance(entity, dict) and entity.get("type") == "text_link" and entity.get("url"):
                values.append(str(entity["url"]))
    domains = []
    for value in values:
        domains.extend(match.group(1).casefold().removeprefix("www.") for match in URL_DOMAIN_RE.finditer(value))
    return domains


def detect_violation(message, flags, allowed_domains=None, custom_ad_terms=None, spam_limits=None):
    raw = str(message.get("text") or message.get("caption") or "")
    text = normalize(raw)
    if flags.get("adult") and any(x in text for x in ADULT_WORDS): return "adult"
    if flags.get("profanity") and _contains_profanity(raw): return "profanity"
    has_link = URL_RE.search(text) or any((e or {}).get("type") in ("url","text_link") for field in ("entities","caption_entities") for e in (message.get(field) or []))
    if flags.get("link") and has_link:
        domains = _linked_domains(message, raw)
        if not domains or any(not _domain_allowed(domain, allowed_domains) for domain in domains):
            return "link"
    if flags.get("invite") and INVITE_RE.search(text): return "invite"
    if flags.get("shortlink") and SHORT_URL_RE.search(text): return "shortlink"
    if flags.get("ads"):
        if any(normalize(term) in text for term in (custom_ad_terms or ()) if len(normalize(term)) >= 2):
            return "ads"
        if any(x in text for x in AD_WORDS):
            return "ads"
        # Catch common sales calls only when a commercial signal and a clear call-to-action coexist.
        commercial = ("فروش", "تخفیف", "قیمت", "محصول", "خدمات", "سفارش", "ارسال رایگان", "فروشگاه")
        call_to_action = ("خرید کن", "همین حالا بخر", "سفارش بده", "دایرکت بده", "پیام بده", "ثبت نام کن", "ثبت‌نام کن", "تماس بگیر", "همین حالا")
        if any(term in text for term in commercial) and any(term in text for term in call_to_action):
            return "ads"
    if flags.get("scam") and any(x in text for x in SCAM_WORDS): return "scam"
    if flags.get("phishing") and any(x in text for x in PHISH_WORDS): return "phishing"
    if flags.get("fake_support") and any(x in text for x in SUPPORT_WORDS): return "fake_support"
    if flags.get("referral") and any(x in text for x in REFERRAL_WORDS): return "referral"
    spam_limits = spam_limits if isinstance(spam_limits, dict) else {}
    try:
        phone_limit = max(2, min(10, int(spam_limits.get("phone_spam", 3))))
    except (TypeError, ValueError):
        phone_limit = 3
    try:
        email_limit = max(2, min(10, int(spam_limits.get("email_spam", 2))))
    except (TypeError, ValueError):
        email_limit = 2
    if flags.get("phone_spam") and len(PHONE_RE.findall(text)) >= phone_limit: return "phone_spam"
    if flags.get("email_spam") and len(EMAIL_RE.findall(text)) >= email_limit: return "email_spam"
    try:
        emoji_limit = max(4, min(100, int(spam_limits.get("emoji_spam", 18))))
    except (TypeError, ValueError):
        emoji_limit = 18
    try:
        caps_min_letters = max(5, min(80, int(spam_limits.get("caps_spam", 20))))
    except (TypeError, ValueError):
        caps_min_letters = 20
    try:
        mention_limit = max(2, min(20, int(spam_limits.get("mention_spam", 5))))
    except (TypeError, ValueError):
        mention_limit = 5
    try:
        hashtag_limit = max(3, min(30, int(spam_limits.get("hashtag_spam", 8))))
    except (TypeError, ValueError):
        hashtag_limit = 8
    if flags.get("mention_spam") and len(MENTION_RE.findall(text)) >= mention_limit: return "mention_spam"
    if flags.get("hashtag_spam") and len(HASHTAG_RE.findall(text)) >= hashtag_limit: return "hashtag_spam"
    if flags.get("repeat_chars") and re.search(r"(.)\1{9,}", text): return "repeat_chars"
    letters = [c for c in raw if c.isalpha()]
    if flags.get("caps_spam") and len(letters) >= caps_min_letters and sum(c.isupper() for c in letters)/len(letters) > .85: return "caps_spam"
    if flags.get("emoji_spam") and len(EMOJI_RE.findall(raw)) >= emoji_limit: return "emoji_spam"
    if flags.get("forward") and any(message.get(k) for k in ("forward_origin","forward_from","forward_from_chat","forward_sender_name")): return "forward"
    if flags.get("files") and any(str(((message.get(k) or {}).get("file_name") or "")).casefold().endswith(DANGEROUS_SUFFIXES) for k in ("document","audio","video")): return "files"
    if flags.get("gambling") and any(x in text for x in GAMBLING_WORDS): return "gambling"
    if flags.get("crypto") and any(x in text for x in CRYPTO_WORDS): return "crypto"
    if flags.get("giveaway") and any(x in text for x in GIVEAWAY_WORDS): return "giveaway"
    if flags.get("fake_identity") and any(x in text for x in FAKE_ID_WORDS): return "fake_identity"
    return None

def label(key):
    if key == "custom_term":
        return "واژه ممنوع سفارشی"
    if key == "slowmode":
        return "ارسال زودتر از فاصله مجاز"
    if str(key).startswith("media_lock:"):
        return "نوع رسانه در تنظیمات گروه قفل شده است"
    return RULES.get(key, {}).get("label", key)
