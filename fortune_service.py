"""Generate elegant Persian fortune cards as image files for Bale."""
import os
import random
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
except Exception:  # graceful fallback; the image still renders
    arabic_reshaper = None
    get_display = None


FORTUNES = [
    ("سپیده‌ی تازه", "راهی که مدتی در ذهنت روشن مانده، با یک قدم کوچک آغاز می‌شود. خبر یا گفت‌وگویی دلگرم‌کننده می‌تواند نگاهت را روشن‌تر کند. عجله نکن؛ نشانه‌ی خوب، آرامش و تصمیم سنجیده است."),
    ("چراغ امید", "موضوعی که مبهم به نظر می‌رسد، کم‌کم روشن‌تر خواهد شد. به قولی که به خودت داده‌ای وفادار بمان و برای شنیدن یک نظر تازه آماده باش. فرصت خوب گاهی در ساده‌ترین اتفاق‌ها پنهان است."),
    ("پیام مهر", "یک رابطه یا دوستی با توجهی کوچک گرم‌تر می‌شود. اگر حرفی در دل داری، زمان مناسبی برای گفت‌وگویی آرام و صادقانه است. مهربانیِ همراه با مرزبندی، راه را هموار می‌کند."),
    ("کلید گشایش", "گره‌ای که بزرگ به نظر می‌رسد، با تقسیم کردنش به چند کار کوچک بازشدنی است. امروز به جای نگرانی، یک قدم عملی بردار. پشتکار تو از شانس مهم‌تر است."),
    ("ستاره‌ی بخت", "نشانه‌ی این فال، فرصت تازه و انتخاب آگاهانه است. پیشنهادی را که به تو می‌رسد با دقت بررسی کن و فقط به هیجان لحظه تکیه نکن. آنچه با ارزش‌هایت هماهنگ باشد ماندگارتر است."),
    ("آرامش دریا", "کمی فاصله گرفتن از شلوغی، پاسخ پرسشی را که دنبالش هستی واضح‌تر می‌کند. لازم نیست همه‌چیز همین امروز حل شود. به خودت فرصت بده و قدم بعدی را با ذهنی آرام انتخاب کن."),
    ("بهار پنهان", "پس از دوره‌ای از انتظار، امکان شروعی تازه وجود دارد. چیزی را که یاد گرفته‌ای دست‌کم نگیر؛ تجربه‌های قبلی می‌توانند راهنمای انتخاب بهترت باشند. امیدت را با عمل همراه کن."),
    ("نامه‌ی خوش", "یک پیام، دیدار یا خبر کوچک می‌تواند روزت را دلپذیرتر کند. برای اتفاق‌های خوب جا باز کن، اما برنامه‌هایت را بر پایه‌ی واقعیت و گفت‌وگوی روشن پیش ببر."),
    ("راه روشن", "در برابر دو انتخاب، آن راهی را بسنج که آرامش و رشد بیشتری به همراه دارد. از پرسیدن سؤال درست نترس. تصمیم خوب، تصمیمی است که دلیلش را می‌دانی."),
    ("ماه نو", "زمان مناسبی برای مرتب کردن خواسته‌ها و کنار گذاشتن یک عادت بی‌فایده است. با برنامه‌ای ساده شروع کن؛ استمرار در کارهای کوچک، نتیجه‌ای بزرگ‌تر می‌سازد."),
    ("دیدار خوش", "ارتباطی سازنده می‌تواند دریچه‌ای تازه باز کند. شنونده‌ی خوبی باش و منظور خودت را روشن بیان کن. همکاری سالم از رقابت بی‌ثمر ارزشمندتر است."),
    ("گنج تجربه", "پاسخی که دنبالش هستی شاید در تجربه‌ای قدیمی نهفته باشد. گذشته را مرور کن، اما در آن نمان. از آموخته‌ها استفاده کن و برای انتخابی تازه آماده شو."),
]


def _shape(text):
    if arabic_reshaper and get_display:
        return get_display(arabic_reshaper.reshape(text))
    return text


def _font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default()


def _wrap(draw, text, font, max_width):
    words = text.split()
    lines, current = [], ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textbbox((0, 0), _shape(trial), font=font)[2] <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def create_fortune_card():
    title, fortune = random.choice(FORTUNES)
    width, height = 1080, 1350
    image = Image.new("RGB", (width, height), "#100d20")
    draw = ImageDraw.Draw(image)

    # Deep violet background with a subtle vertical gradient.
    top = (17, 13, 35)
    bottom = (42, 24, 57)
    for y in range(height):
        ratio = y / max(1, height - 1)
        color = tuple(int(top[i] * (1-ratio) + bottom[i] * ratio) for i in range(3))
        draw.line((0, y, width, y), fill=color)

    # Restrained star field and ornate double frame.
    for _ in range(95):
        x, y = random.randint(35, width-35), random.randint(35, height-35)
        radius = random.choice([2, 3, 4])
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill="#78618e")
    gold = "#e7c77d"
    draw.rounded_rectangle((38, 38, width-38, height-38), radius=34, outline=gold, width=4)
    draw.rounded_rectangle((57, 57, width-57, height-57), radius=27, outline="#8e744c", width=2)

    title_font = _font(58, True)
    main_font = _font(43)
    small_font = _font(27)
    brand_font = _font(29, True)

    def centered(y, text, font, fill):
        shaped = _shape(text)
        box = draw.textbbox((0, 0), shaped, font=font)
        draw.text(((width-(box[2]-box[0]))/2, y), shaped, font=font, fill=fill)

    centered(105, "فال امروز شما", _font(38, True), "#f6e8c7")
    centered(190, "✦", _font(64, True), gold)
    centered(300, title, title_font, gold)
    draw.line((180, 405, width-180, 405), fill="#9d8053", width=3)

    lines = _wrap(draw, fortune, main_font, 790)
    line_height = 78
    total_height = len(lines) * line_height
    start_y = max(485, (height-total_height)//2 - 15)
    for index, line in enumerate(lines):
        centered(start_y + index*line_height, line, main_font, "#fff8ed")

    centered(1110, "این فال برای سرگرمی و الهام است؛ انتخاب با توست.", small_font, "#d8c8b3")
    draw.line((250, 1180, width-250, 1180), fill="#9d8053", width=2)
    centered(1210, "『 Masih Hackring 』", brand_font, gold)
    centered(1260, "MASIH GUARD BALE", _font(22), "#c8b8d5")

    temp = tempfile.NamedTemporaryFile(prefix="masih_fal_", suffix=".png", delete=False)
    path = temp.name
    temp.close()
    image.save(path, format="PNG", optimize=True)
    return path, title, fortune
