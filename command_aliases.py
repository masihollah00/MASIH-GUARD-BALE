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
    ("فعال‌سازی ", "/activate_group "),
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
    ("قیمت تون", "/market ton"),
    ("قیمت بیت کوین", "/market btc"),
    ("قیمت اتریوم", "/market eth"),
    ("قیمت طلا", "/market gold"),
    ("قیمت دلار", "/market usd"),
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
    ("تنظیم پیام آغازین ", "تنظیم متن استارت "),
    ("پیش‌نمایش پیام آغازین", "پیش‌نمایش استارت"),
    ("پیام آغازین پیش‌فرض", "استارت پیش‌فرض"),
    ("تنظیم متن راهنمای ربات ", "تنظیم متن راهنما "),
    ("پیش‌نمایش راهنمای ربات", "پیش‌نمایش راهنما"),
    ("راهنمای پیش‌فرض", "راهنما پیش‌فرض"),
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
        "🛡 <b>راهنمای ساده و کامل MASIH GUARD</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "همه فرمان‌های زیر فارسی هستند؛ متن فرمان را همان‌طور که نوشته شده بفرست. "
        "عدد فارسی و انگلیسی هر دو پذیرفته می‌شوند.\n\n"
        "🚀 <b>شروع و حساب کاربری</b>\n"
        "• <code>شروع</code> — راه‌اندازی ربات\n"
        "• <code>پنل</code> — بازکردن پنل اصلی\n"
        "• <code>راهنما</code> — نمایش همین راهنما\n"
        "• <code>شناسه من</code> — دیدن شناسه حساب\n"
        "• <code>وضعیت من</code> — دیدن وضعیت دسترسی\n"
        "• <code>بررسی ربات</code> — آزمایش پاسخ‌گویی ربات\n\n"
        "✍️ <b>فونت و متن</b>\n"
        "• <code>فونت مسیح</code> — نمایش سبک‌های نوشتاری\n"
        "• <code>فونت متن دلخواه</code> — تبدیل متن دلخواه\n"
        "• <code>بیو</code>، <code>بیو متوسط</code>، <code>بیو بلند</code> — ساخت متن معرفی\n\n"
        "🛡 <b>مدیریت گروه | فقط مدیر یا مالک همان گروه</b>\n"
        "• <code>آمار گروه</code> — آمار فعالیت ثبت‌شده\n"
        "• روی پیام عضو ریپلای کن: <code>سکوت ۱۰</code>، <code>رفع سکوت</code>، <code>بن</code>، <code>آنبن</code> یا <code>اخراج</code>\n"
        "• روی پیام ریپلای کن: <code>پین</code> یا <code>برداشتن پین</code>\n"
        "• <code>تنظیم خوشامد متن دلخواه</code> — تنظیم پیام ورود\n"
        "• <code>خوشامد پیش‌فرض</code> و <code>پیش‌نمایش خوشامد</code>\n"
        "• <code>تنظیم خداحافظی متن دلخواه</code>، <code>خداحافظ پیش‌فرض</code> و <code>پیش‌نمایش خداحافظی</code>\n"
        "• <code>تنظیم جوین @نام‌کانال</code>، <code>لغو جوین</code>، <code>وضعیت عضویت اجباری</code>\n"
        "• <code>تنظیم دعوت ۱</code> تا <code>تنظیم دعوت ۳</code>، <code>لغو دعوت</code>، <code>وضعیت دعوت اجباری</code>\n"
        "• روی پیام عضو ریپلای کن و <code>ثبت اصل</code> بفرست — ثبت یا به‌روزرسانی اصل (فقط مدیر گروه)\n"
        "• روی پیام همان عضو ریپلای کن و <code>اصل</code> یا <code>اصل بده</code> بفرست — ربات متن اصلی را به‌صورت ریپلای می‌فرستد؛ <code>اصل من</code> برای دریافت اصل خودت\n"
        "• برای حذف، مدیر روی پیام عضو ریپلای کند و <code>حذف اصل</code> بفرستد\n"
        "• <code>بازی</code> و <code>مافیا</code> — سرگرمی گروهی بدون شرط‌بندی\n\n"
        "💎 <b>الماس و اشتراک</b>\n"
        "• <code>الماس</code> — دیدن موجودی\n"
        "• <code>پاداش روزانه</code> — دریافت پاداش روزانه\n"
        "• <code>لینک دعوت</code> — دریافت پیوند دعوت اختصاصی\n"
        "• <code>تاریخچه الماس</code> و <code>رتبه‌بندی الماس</code>\n"
        "• <code>اشتراک</code> — دیدن بسته‌های اشتراک\n"
        "• <code>درخواست اشتراک ۳۰</code>، <code>درخواست اشتراک ۶۰</code>، <code>درخواست اشتراک ۹۰</code>\n"
        "• <code>خرید اشتراک با الماس ۳۰</code>، <code>خرید اشتراک با الماس ۶۰</code>، <code>خرید اشتراک با الماس ۹۰</code>\n"
        "• <code>انتقال الماس به شناسه مبلغ</code> — انتقال از موجودی خودت\n\n"
        "🧰 <b>ابزارها و خدمات</b>\n"
        "• <code>تقویم</code> — تاریخ امروز و مناسبت‌ها\n"
        "• <code>فال</code> — سرگرمی تصویری\n"
        "• <code>بازار</code> یا <code>قیمت دلار</code>، <code>قیمت طلا</code>، <code>قیمت تون</code> — دریافت نرخ مرجع\n"
        "• <code>پشتیبانی</code> — ثبت درخواست یا گزارش مشکل\n\n"
        "👑 <b>فرمان‌های مالک ربات | فقط مالک اصلی</b>\n"
        "• <code>افزودن مدیر ربات شناسه</code>، <code>حذف مدیر ربات شناسه</code>، <code>فهرست مدیران</code>\n"
        "• <code>آمار کاربران ربات</code> — آمار سامانه\n"
        "• <code>تمدید اعتبار کاربر شناسه روز</code> — تمدید دسترسی کاربر\n"
        "• <code>تمدید اعتبار گروه شناسه‌گروه روز</code> — تمدید دسترسی گروه\n"
        "• <code>ثبت اشتراک گروه شناسه‌گروه روز</code> — ثبت یا تمدید گروه از گفت‌وگوی خصوصی مالک\n"
        "• <code>فعال‌سازی ۳۰</code> — فعال‌سازی یا تمدید گروه از داخل همان گروه\n"
        "• <code>هدیه الماس شناسه مبلغ</code> — هدیه الماس\n"
        "• <code>نمایش درخواست‌های ویژه</code>، <code>تأیید درخواست ویژه شماره</code>، <code>رد درخواست ویژه شماره</code>\n"
        "• <code>فهرست درخواست‌های پشتیبانی</code>، <code>پاسخ به درخواست پشتیبانی شماره متن</code>، <code>بستن درخواست پشتیبانی شماره</code>\n"
        "• <code>اطلاعات کانال @نام</code>، <code>ارسال پست کانال @نام | متن</code>، <code>حذف پست کانال @نام شناسه‌پیام</code>\n"
        "• <code>سنجاق پست کانال @نام شناسه‌پیام</code> و <code>برداشتن سنجاق کانال @نام</code>\n\n"
        "🔒 <b>نکته امنیتی</b>\n"
        "فرمان‌های مدیریتی فقط با دسترسی معتبر اجرا می‌شوند. اگر ربات مجوز لازم را نداشته باشد، عملیات انجام نمی‌شود. "
        "بازی‌ها امتیازی و تفریحی‌اند و هیچ شرط‌بندی یا جایزه پولی ندارند.\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "『 Masih Hackring 』"
    )
