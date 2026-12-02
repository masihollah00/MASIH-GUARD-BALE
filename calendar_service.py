"""Persian, Hijri and Gregorian calendar formatter."""
from datetime import datetime
import jdatetime
from hijridate import Gregorian
from config import TIMEZONE
FA_WEEKDAYS = ['دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه', 'شنبه', 'یکشنبه']
AR_WEEKDAYS = ['الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت', 'الأحد']
FA_MONTHS = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند']
EN_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
EN_WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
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
    wd = greg.weekday()
    return (f'▪️ زمان : {now:%H:%M:%S}\n'
            f'▪️ تاریخ خورشیدی : <b>{FA_MONTHS[jalali.month-1]} , {FA_WEEKDAYS[wd]} , {jalali:%Y/%m/%d}</b>\n'
            f'▪️ تاریخ قمری : <b>{hijri.month_name("ar")} , {AR_WEEKDAYS[wd]} , {hijri.year:04d}/{hijri.month:02d}/{hijri.day:02d}</b>\n'
            f'▪️ تاریخ میلادی : <b>{EN_MONTHS[greg.month-1]} , {EN_WEEKDAYS[wd]} , {greg:%Y/%m/%d}</b>\n\n'
            f'▪️ روز های سپری شده : <b>{passed} روز</b>\n'
            f'▪️ روز های باقی مانده : <b>{remain} روز</b>')
def observance_image_url(now=None):
    now = now or datetime.now(TIMEZONE)
    j = jdatetime.date.fromgregorian(date=now.date())
    return f'https://mainsv.esetapi.ir/Monasebat/{j.year}_{j.month}.png'
