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
    ("خرید اشتراک الماسی ", "/buyvip "),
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
        "🛡 <b>راهنمای فارسی MASIH GUARD</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "تمام عبارت‌های زیر را همان‌طور که نوشته شده در گفت‌وگوی ربات یا گروه ارسال کن؛ "
        "نوشتن فرمان‌های انگلیسی الزامی نیست.\n\n"
        "🚀 <b>شروع و حساب کاربری</b>\n"
        "• شروع\n• پنل\n• راهنمای ربات\n• شناسه من\n• وضعیت من\n• بررسی ربات\n\n"
        "🛡 <b>مدیریت گروه</b>\n"
        "• پنل گروه\n• آمار گروه\n• وضعیت محافظ\n• تنظیم جوین @نام‌کانال\n"
        "• لغو جوین\n• وضعیت جوین\n• تنظیم دعوت ۱ تا ۳\n• لغو دعوت\n"
        "• بن، اخراج، سکوت ۱۰، رفع سکوت، پین، برداشتن پین\n"
        "• افزودن نام بن دلخواه\n• فهرست نام‌های سفارشی\n\n"
        "🎮 <b>بازی و سرگرمی</b>\n"
        "• بازی\n• شروع مافیا\n• مرکز بازی\n• فال\n• تقویم\n\n"
        "💎 <b>الماس و اشتراک</b>\n"
        "• الماس\n• پاداش روزانه\n• لینک دعوت\n• تاریخچه الماس\n"
        "• رتبه‌بندی الماس\n• هدیه الماس شناسه مبلغ\n• انتقال الماس به شناسه مبلغ\n"
        "• اشتراک\n• درخواست اشتراک ۳۰ یا ۶۰ یا ۹۰\n"
        "• خرید اشتراک با الماس ۳۰ یا ۶۰ یا ۹۰\n\n"
        "📊 <b>بازار و پشتیبانی</b>\n"
        "• بازار\n• قیمت تون، قیمت طلا، قیمت دلار، قیمت بیت کوین، قیمت اتریوم\n"
        "• پشتیبانی\n• لغو درخواست\n\n"
        "👑 <b>فرمان‌های ویژه مالک</b>\n"
        "• افزودن مدیر ربات شناسه\n• حذف مدیر ربات شناسه\n• فهرست مدیران\n"
        "• تمدید اعتبار کاربر شناسه روز\n• تمدید اعتبار گروه شناسه روز\n"
        "• آمار کاربران ربات\n• فهرست درخواست‌های پشتیبانی\n"
        "• پاسخ به درخواست پشتیبانی شماره متن\n• بستن درخواست پشتیبانی شماره\n"
        "• تأیید درخواست ویژه شماره\n• رد درخواست ویژه شماره\n"
        "• نمایش درخواست‌های ویژه\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "『 Masih Hackring 』"
    )
