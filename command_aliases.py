"""Persian-first command aliases for every user-facing MASIH GUARD command."""
import re

_TRANSLATION = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

def _norm(value):
    value = str(value or "").replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    value = re.sub(r"\s+", " ", value).strip().casefold()
    return value

# Each entry maps a natural Persian phrase to the existing internal handler command.
# The internal command remains unchanged, so old features and stored data are preserved.
ALIASES = [
    ("راهنما", "/help"),
    ("آیدی من", "/myid"),
    ("وضعیت حساب", "/status"),
    ("پینگ", "/ping"),
    ("آمار سامانه", "/owner_stats"),
    ("نمایش درخواست‌های ویژه", "/viporders"),
    ("فهرست درخواست‌های ویژه", "/viporders"),
    ("رد درخواست ویژه ", "/vipreject "),
    ("تأیید درخواست ویژه ", "/vipapprove "),
    ("تایید درخواست ویژه ", "/vipapprove "),
    ("پاسخ به درخواست پشتیبانی ", "/supportreply "),
    ("بستن درخواست پشتیبانی ", "/supportclose "),
    ("فعال‌سازی ویژه کاربر ", "/supportvip "),
    ("فعال‌سازی اشتراک ", "/activate_group "),
    ("ثبت اشتراک گروه ", "/activate_group "),
    ("تمدید اشتراک گروه ", "/grant_group "),
    ("تمدید دسترسی گروه ", "/grant_group "),
    ("تمدید اشتراک کاربر ", "/grant "),
    ("تمدید گروه از درخواست پشتیبانی ", "/supportgroup "),
    ("فهرست درخواست‌های پشتیبانی", "/supporttickets"),
    ("صف درخواست‌های پشتیبانی", "/supporttickets"),
    ("درخواست‌های پشتیبانی", "/supporttickets"),
    ("اطلاعات کانال ", "/channel_info "),
    ("ارسال پست کانال ", "/channel_post "),
    ("حذف پست کانال ", "/channel_delete "),
    ("سنجاق پست کانال ", "/channel_pin "),
    ("برداشتن سنجاق کانال ", "/channel_unpin "),
    ("افزودن مدیر ربات ", "/addadmin "),
    ("افزودن ادمین ", "/addadmin "),
    ("حذف مدیر ربات ", "/removeadmin "),
    ("حذف ادمین ", "/removeadmin "),
    ("تمدید اعتبار گروه ", "/grant_group "),
    ("تمدید اعتبار کاربر ", "/grant "),
    ("تمدید کاربر ", "/grant "),
    ("تمدید گروه ", "/grant_group "),
    ("هدیه الماس ", "/gift "),
    ("ارسال الماس به ", "/tip "),
    ("انتقال الماس به ", "/tip "),
    ("خرید اشتراک با الماس ", "/buyvip "),
    ("خرید اشتراک الماسی ", "/buyvip "),
    ("خرید اشتراک ", "/vip "),
    ("درخواست اشتراک ", "/vip "),
    ("اطلاعات کانال ", "/channel_info "),
    ("ارسال پست کانال ", "/channel_post "),
    ("حذف پست کانال ", "/channel_delete "),
    ("سنجاق پست کانال ", "/channel_pin "),
    ("برداشتن سنجاق کانال ", "/channel_unpin "),
    ("قیمت بازار ", "/market "),
    ("قیمت ارز ", "/market "),
    ("وضعیت محافظ", "/guardstatus"),
    ("وضعیت عضویت اجباری", "/joinstatus"),
    ("وضعیت دعوت اجباری", "/addstatus"),
    ("تنظیم عضویت اجباری ", "/setjoin "),
    ("تنظیم جوین ", "/setjoin "),
    ("لغو عضویت اجباری", "/unsetjoin"),
    ("لغو جوین", "/unsetjoin"),
    ("تنظیم شرط دعوت ", "/setadd "),
    ("تنظیم دعوت ", "/setadd "),
    ("لغو شرط دعوت", "/unsetadd"),
    ("لغو دعوت", "/unsetadd"),
    ("فهرست مدیران", "/admins"),
    ("فهرست مدیران ربات", "/admins"),
    ("مدیران ربات", "/admins"),
    ("آمار کاربران ربات", "/owner_stats"),
    ("آمار مدیریتی ربات", "/owner_stats"),
    ("آمار ربات", "/owner_stats"),
    ("شناسه کاربری من", "/myid"),
    ("تاریخچه الماس", "/diamondhistory"),
    ("سوابق الماس", "/diamondhistory"),
    ("شناسه من", "/myid"),
    ("شناسه کاربری", "/myid"),
    ("وضعیت حساب من", "/status"),
    ("وضعیت اشتراک من", "/status"),
    ("وضعیت من", "/status"),
    ("اعتبار من", "/status"),
    ("بررسی اتصال ربات", "/ping"),
    ("بررسی ربات", "/ping"),
    ("ربات فعالی", "/ping"),
    ("راهنمای ربات", "/help"),
    ("فهرست فرمان‌ها", "/help"),
    ("فهرست دستورات", "/help"),
    ("دستورات", "/help"),
    ("دستورها", "/help"),
    ("شروع ربات", "/start"),
    ("شروع", "/start"),
    ("پنل مدیریت", "/panel"),
    ("پنل ربات", "/panel"),
    ("باز کردن پنل", "/panel"),
    ("مرکز بازی‌ها", "/games"),
    ("فهرست بازی‌ها", "/games"),
    ("بازی‌ها", "/games"),
    ("بازی ها", "/games"),
    ("بازی", "/games"),
    ("شروع مافیا", "/mafia"),
    ("پنل مافیا", "/mafia"),
    ("مافیای آنلاین", "/mafia"),
    ("مافیا", "/mafia"),
    ("باز کردن مینی‌اپ", "/miniapp"),
    ("باز کردن مینی اپ", "/miniapp"),
    ("مرکز مینی‌اپ", "/miniapp"),
    ("مرکز بازی", "/miniapp"),
    ("بازار", "/market"),
    ("قیمت‌ها", "/market"),
    ("قیمت ها", "/market"),
    ("قیمت", "/market"),
    ("رتبه‌بندی الماس", "/diamondtop"),
    ("برترین دارندگان الماس", "/diamondtop"),
    ("تاریخچه الماس", "/diamondhistory"),
    ("سوابق الماس", "/diamondhistory"),
    ("لینک دعوت", "/referral"),
    ("دعوت دوستان", "/referral"),
    ("پاداش روزانه", "/daily"),
    ("الماس روزانه", "/daily"),
    ("موجودی الماس", "/diamonds"),
    ("الماس", "/diamonds"),
    ("اشتراک ویژه", "/vip"),
    ("ویژه", "/vip"),
    ("اشتراک", "/vip"),
    ("پشتیبانی", "/support"),
    ("مرکز پشتیبانی", "/support"),
    ("تقویم", "/calendar"),
    ("تاریخ امروز", "/calendar"),
    ("تاریخ", "/calendar"),
    ("فال", "/fortune"),
    ("تأیید سفارش ویژه ", "/vipapprove "),
    ("تایید سفارش ویژه ", "/vipapprove "),
    ("رد سفارش ویژه ", "/vipreject "),
    ("تأیید درخواست VIP ", "/vipapprove "),
    ("رد درخواست VIP ", "/vipreject "),
    ("لغو درخواست", "/cancel"),
]

def translate_persian_command(text):
    """Translate a Persian command phrase to the existing command parser format."""
    raw = str(text or "").strip()
    if not raw:
        return raw
    # Keep slash commands working for backward compatibility.
    if raw.startswith("/"):
        return raw.translate(_TRANSLATION)
    normalized = _norm(raw)
    for phrase, command in ALIASES:
        key = _norm(phrase)
        if phrase.endswith(" "):
            if normalized == key or normalized.startswith(key + " "):
                tail = normalized[len(key):].strip().translate(_TRANSLATION)
                return command.rstrip() + (" " + tail if tail else "")
        elif normalized == key:
            return command
    return raw

def persian_help_text():
    return (
        "🛡 <b>راهنمای فارسی و فهرست فرمان‌های MASIH GUARD</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "فرمان‌ها را دقیقاً از داخل کادرهای قابل‌کپی بردار و در گفت‌وگو یا گروه بفرست.\n"
        "اعداد فارسی و انگلیسی پذیرفته می‌شوند. فرمان‌های مدیریتی فقط برای سطح دسترسی مشخص‌شده اجرا می‌شوند.\n\n"
        "🚀 <b>شروع و حساب کاربری</b>\n"
        "• <code>شروع</code> — راه‌اندازی ربات و بررسی دوره آزمایشی\n"
        "• <code>پنل</code> — پنل اصلی\n"
        "• <code>راهنما</code> — همین فهرست\n"
        "• <code>شناسه من</code> — نمایش شناسه عددی\n"
        "• <code>وضعیت من</code> — بررسی اعتبار شخصی\n"
        "• <code>بررسی ربات</code> — آزمایش پاسخ‌گویی\n\n"
        "🔤 <b>بیو و فونت عمومی</b>\n"
        "• <code>بیو</code> — یک بیوی فارسی کوتاه\n"
        "• <code>بیو متوسط</code> — بیوی حدود ۳۰۰ کلمه\n"
        "• <code>بیو بلند</code> — بیوی حدود ۴۰۰ کلمه\n"
        "• <code>فونت ALI</code> یا <code>فونت MMD</code> — ۲۰۰ نمونه در صفحه‌های ۱۰تایی\n\n"
        "🛡 <b>مدیریت گروه — فقط مدیر یا مالک همان گروه</b>\n"
        "• <code>پنل گروه</code>، <code>آمار گروه</code>\n"
        "• با ریپلای: <code>سکوت ۱۰</code>، <code>رفع سکوت</code>، <code>بن</code>، <code>آنبن</code>، <code>اخراج</code>\n"
        "• با ریپلای: <code>پین</code>، <code>برداشتن پین</code>\n"
        "• <code>لینک گروه</code> — دریافت لینک دعوت\n"
        "• <code>تنظیم خوشامد متن دلخواه</code> — متن اختصاصی گروه\n"
        "• <code>خوشامد پیش‌فرض</code>، <code>پیش‌نمایش خوشامد</code>\n"
        "• متغیرهای متن خوشامد: <code>{name}</code>، <code>{group}</code>، <code>{time}</code>، <code>{date}</code>\n"
        "• <code>تنظیم جوین @Channel</code>، <code>لغو جوین</code>، <code>وضعیت جوین</code>\n"
        "• <code>تنظیم دعوت ۱</code> تا <code>تنظیم دعوت ۳</code>، <code>لغو دعوت</code>، <code>وضعیت دعوت</code>\n"
        "• <code>قفل لینک</code>، <code>قفل تبلیغات</code>، <code>قفل توهین</code>، <code>وضعیت فیلترها</code>\n"
        "• <code>فعال‌سازی همه فیلترها</code>، <code>غیرفعال‌سازی همه فیلترها</code>\n"
        "• <code>بازی</code>، <code>شروع مافیا</code>\n\n"
        "💎 <b>الماس و اشتراک کاربران</b>\n"
        "• <code>الماس</code>، <code>پاداش روزانه</code>، <code>لینک دعوت</code>\n"
        "• <code>تاریخچه الماس</code>، <code>رتبه‌بندی الماس</code>\n"
        "• <code>انتقال الماس به شناسه مبلغ</code> — انتقال از موجودی خودت\n"
        "• <code>اشتراک</code> — دیدن بسته‌ها\n"
        "• <code>درخواست اشتراک ۳۰</code>، <code>درخواست اشتراک ۶۰</code>، <code>درخواست اشتراک ۹۰</code>\n"
        "• <code>خرید اشتراک با الماس ۳۰</code>، <code>خرید اشتراک با الماس ۶۰</code>، <code>خرید اشتراک با الماس ۹۰</code>\n"
        "• <code>پشتیبانی</code> — ثبت درخواست یا گزارش مشکل\n\n"
        "👑 <b>مدیریت ربات — فقط مالک اصلی</b>\n"
        "• <code>افزودن مدیر ربات شناسه</code>، <code>حذف مدیر ربات شناسه</code>، <code>فهرست مدیران</code>\n"
        "• <code>آمار کاربران ربات</code> — آمار مدیریتی\n"
        "• <code>تمدید اعتبار کاربر شناسه روز</code> — تمدید دسترسی کاربر\n"
        "• <code>تمدید اشتراک گروه شناسه‌گروه روز</code> — تمدید گروه از پیوی مالک\n"
        "• <code>فعال‌سازی ۳۰</code> — تمدید همان گروه؛ دستور را داخل گروه مقصد بفرست\n"
        "• <code>ثبت اشتراک گروه شناسه‌گروه روز</code> — ثبت/تمدید گروه از پیوی مالک\n"
        "• <code>هدیه الماس شناسه مبلغ</code> — فقط مالک\n"
        "• <code>نمایش درخواست‌های ویژه</code>، <code>تأیید درخواست ویژه شماره</code>، <code>رد درخواست ویژه شماره</code>\n"
        "• <code>فهرست درخواست‌های پشتیبانی</code>\n"
        "• <code>پاسخ به درخواست پشتیبانی شماره متن</code>، <code>بستن درخواست پشتیبانی شماره</code>\n"
        "• <code>فعال‌سازی ویژه کاربر شماره‌درخواست روز</code>\n"
        "• <code>تمدید گروه از درخواست پشتیبانی شماره‌درخواست شناسه‌گروه روز</code>\n"
        "• فرمان‌های کانال: <code>اطلاعات کانال @نام</code>، <code>ارسال پست کانال @نام | متن</code>، <code>حذف پست کانال @نام شناسه‌پیام</code>\n"
        "• <code>سنجاق پست کانال @نام شناسه‌پیام</code>، <code>برداشتن سنجاق کانال @نام</code>\n\n"
        "📊 <b>بازار و ابزارها</b>\n"
        "• <code>بازار</code>، <code>قیمت تون</code>، <code>قیمت بیت کوین</code>، <code>قیمت اتریوم</code>، <code>قیمت طلا</code>، <code>قیمت دلار</code>\n"
        "• <code>تقویم</code>، <code>فال</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "⛔ اگر فرمان مدیریتی را بدون دسترسی بفرستی، ربات باید پیام محدودیت دسترسی نمایش دهد و هیچ تغییری اعمال نکند.\n"
        "『 Masih Hackring 』"
    )
