"""نمایش تاریخ خورشیدی، قمری و میلادی با نگارش فارسی."""
from datetime import datetime
import jdatetime
from hijridate import Gregorian
from config import TIMEZONE

FA_WEEKDAYS = ['دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه', 'شنبه', 'یکشنبه']
FA_MONTHS = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند']
GREGORIAN_MONTHS_FA = ['ژانویه', 'فوریه', 'مارس', 'آوریل', 'مه', 'ژوئن', 'ژوئیه', 'اوت', 'سپتامبر', 'اکتبر', 'نوامبر', 'دسامبر']
HIJRI_MONTHS_FA = ['محرم', 'صفر', 'ربیع‌الاول', 'ربیع‌الثانی', 'جمادی‌الاول', 'جمادی‌الثانی', 'رجب', 'شعبان', 'رمضان', 'شوال', 'ذی‌القعده', 'ذی‌الحجه']
_DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


def _fa_number(value):
    return str(value).translate(_DIGITS)


def format_today(now=None):
    now = now or datetime.now(TIMEZONE)
    greg = now.date()
    jalali = jdatetime.date.fromgregorian(date=greg)
    hijri = Gregorian(greg.year, greg.month, greg.day).to_hijri()
    passed = jalali.timetuple().tm_yday
    year_start = jdatetime.date(jalali.year, 1, 1).togregorian()
    next_start = jdatetime.date(jalali.year + 1, 1, 1).togregorian()
    total = (next_start - year_start).days
    remain = total - passed
    weekday = FA_WEEKDAYS[greg.weekday()]
    return (
        '🗓️ <b>تقویم امروز</b>\n'
        '━━━━━━━━━━━━━━━━━━\n'
        f'🕒 <b>ساعت:</b> {_fa_number(now.strftime("%H:%M:%S"))}\n'
        f'☀️ <b>تاریخ خورشیدی:</b> {weekday}، {_fa_number(jalali.day)} {FA_MONTHS[jalali.month - 1]} {_fa_number(jalali.year)}\n'
        f'🌙 <b>تاریخ قمری:</b> {weekday}، {_fa_number(hijri.day)} {HIJRI_MONTHS_FA[hijri.month - 1]} {_fa_number(hijri.year)}\n'
        f'🌍 <b>تاریخ میلادی:</b> {weekday}، {_fa_number(greg.day)} {GREGORIAN_MONTHS_FA[greg.month - 1]} {_fa_number(greg.year)}\n'
        '━━━━━━━━━━━━━━━━━━\n'
        f'📆 <b>روزهای سپری‌شده از سال خورشیدی:</b> {_fa_number(passed)}\n'
        f'⏳ <b>روزهای باقی‌مانده تا پایان سال:</b> {_fa_number(remain)}'
    )


def observance_image_url(now=None):
    now = now or datetime.now(TIMEZONE)
    j = jdatetime.date.fromgregorian(date=now.date())
    return f'https://mainsv.esetapi.ir/Monasebat/{j.year}_{j.month}.png'
