import re

"""200 decorative text styles ported from the Telegram bot style engine."""
_LATIN = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
def _range_map(upper_start, lower_start=None, upper_count=26, lower_count=26):
    src, dst = _LATIN, []
    if upper_start is not None:
        dst.extend(chr(upper_start+i) for i in range(26))
    else:
        dst.extend("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    if lower_start is not None:
        dst.extend(chr(lower_start+i) for i in range(26))
    else:
        dst.extend("abcdefghijklmnopqrstuvwxyz")
    return str.maketrans(src, "".join(dst))

FONT_MAPS = [
 str.maketrans(_LATIN, "𝔸𝔹ℂ𝔻𝔼𝔽𝔾ℍ𝕀𝕁𝕂𝕃𝕄ℕ𝕆ℙℚℝ𝕊𝕋𝕌𝕍𝕎𝕏𝕐ℤ𝕒𝕓𝕔𝕕𝕖𝕗𝕘𝕙𝕚𝕛𝕜𝕝𝕞𝕟𝕠𝕡𝕢𝕣𝕤𝕥𝕦𝕧𝕨𝕩𝕪𝕫"),
 str.maketrans(_LATIN, "𝘈𝘉𝘊𝘋𝘌𝘍𝘎𝘏𝘐𝘑𝘒𝘓𝘔𝘕𝘖𝘗𝘘𝘙𝘚𝘛𝘜𝘝𝘞𝘟𝘠𝘡𝘢𝘣𝘤𝘥𝘦𝘧𝘨𝘩𝘪𝘫𝘬𝘭𝘮𝘯𝘰𝘱𝘲𝘳𝘴𝘵𝘶𝘷𝘸𝘹𝘺𝘻"),
 str.maketrans(_LATIN, "ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ"),
 _range_map(0x1D400,0x1D41A), # bold
 _range_map(0x1D434,0x1D44E), # italic
 _range_map(0x1D468,0x1D482), # bold italic
 _range_map(0x1D49C,0x1D4B6), # script
 _range_map(0x1D4D0,0x1D4EA), # bold script
 _range_map(0x1D504,0x1D51E), # fraktur
 _range_map(0x1D56C,0x1D586), # bold fraktur
 _range_map(0x1D538,0x1D552), # double-struck
 _range_map(0x1D5A0,0x1D5BA), # sans
 _range_map(0x1D5D4,0x1D5EE), # sans bold
 _range_map(0x1D608,0x1D622), # sans italic
 _range_map(0x1D63C,0x1D656), # sans bold italic
 _range_map(0x1D670,0x1D68A), # monospace
 str.maketrans(_LATIN, "ⒶⒷⒸⒹⒺⒻⒼⒽⒾⒿⓀⓁⓂⓃⓄⓅⓆⓇⓈⓉⓊⓋⓌⓍⓎⓏⓐⓑⓒⓓⓔⓕⓖⓗⓘⓙⓚⓛⓜⓝⓞⓟⓠⓡⓢⓣⓤⓥⓦⓧⓨⓩ"),
 str.maketrans(_LATIN, "🄰🄱🄲🄳🄴🄵🄶🄷🄸🄹🄺🄻🄼🄽🄾🄿🅀🅁🅂🅃🅄🅅🅆🅇🅈🅉abcdefghijklmnopqrstuvwxyz"),
]
FONT_NAMES = [
 "دوبل‌استراک", "ایتالیک", "فول‌ویدث", "بولد", "ایتالیک کلاسیک", "بولد ایتالیک", "اسکریپت", "اسکریپت بولد", "فرکتور", "فرکتور بولد", "دوبل‌لاین", "سن‌سریف", "سن‌سریف بولد", "سن‌سریف ایتالیک", "سن‌سریف بولد ایتالیک", "مونو‌اسپیس", "دایره‌ای", "کادر مربع"
]
FONT_WRAPPERS = [
 ("✨ ستاره‌ای", "✦ {} ✦"), ("🌟 درخشان", "🌟 {} 🌟"), ("💜 قلبی", "💜 {} 💜"), ("🖤 تیره", "🖤 {} 🖤"),
 ("⚡ برقی", "⚡ {} ⚡"), ("🔥 آتشی", "🔥 {} 🔥"), ("🌈 رنگین‌کمانی", "🌈 {} 🌈"), ("👑 سلطنتی", "♛ {} ♛"),
 ("༺ سلطنتی ۲", "༺ {} ༻"), ("꧁ فانتزی", "꧁ {} ꧂"), ("『 کادری ۱ 』", "『 {} 』"), ("【 کادری ۲ 】", "【 {} 】"),
 ("《 کادری ۳ 》", "《 {} 》"), ("〈 کادری ۴ 〉", "〈 {} 〉"), ("• نقطه‌ای", "• {} •"), ("⋆ ستاره‌ای ۲", "⋆｡ {} ｡⋆"),
 ("♡ قلب توخالی", "♡ {} ♡"), ("ღ قلبی ۲", "ღ {} ღ"), ("ツ ژاپنی", "ツ {} ツ"), ("メ ژاپنی ۲", "メ {} メ"),
 ("〆 ژاپنی ۳", "〆 {} 〆"), ("彡 سایه‌ای", "彡 {} 彡"), ("乂 ضربدری", "乂 {} 乂"), ("× ضربدری ۲", "× {} ×"),
 ("➳ پیکانی", "➳ {} ➳"), ("➤ پیکانی ۲", "➤ {} ➤"), ("☯ نمادین", "☯ {} ☯"), ("☾ ماه", "☾ {} ☽"),
 ("༄ تزئینی", "༄ {} ༄"), ("𓆩 قاب ۱", "𓆩 {} 𓆪"), ("⫷ قاب ۲", "⫷ {} ⫸"), ("༒ تاریک", "༒ {} ༒")
]


EXTRA_FONT_WRAPPERS = [
    ("نئونی", "✧ {} ✧"),
    ("الماسی", "◇ {} ◇"),
    ("شاهانه", "♛ {} ♛"),
    ("ستارهٔ دنباله‌دار", "☄ {} ☄"),
    ("خورشیدی", "☀ {} ☀"),
    ("ماه‌تاب", "☾ {} ☽"),
    ("برگی", "❧ {} ❧"),
    ("گل‌دار", "❀ {} ❀"),
    ("گل رز", "🌹 {} 🌹"),
    ("شعله", "♨ {} ♨"),
    ("موجی", "≈ {} ≈"),
    ("کریستالی", "◈ {} ◈"),
    ("هندسی", "◆ {} ◆"),
    ("کمانی", "⌁ {} ⌁"),
    ("خطی", "═ {} ═"),
    ("دوخطی", "╬ {} ╬"),
    ("کلاسیک", "❖ {} ❖"),
    ("نقش‌دار", "۞ {} ۞"),
    ("ستارهٔ هشت‌پر", "✵ {} ✵"),
    ("ستارهٔ چهارپر", "✣ {} ✣"),
    ("قاب پررنگ", "【 {} 】"),
    ("قاب زاویه‌ای", "⟪ {} ⟫"),
    ("قاب دوبل", "《 {} 》"),
    ("قاب مثلثی", "⟬ {} ⟭"),
    ("قاب موج", "≋ {} ≋"),
    ("خط‌چین", "┄ {} ┄"),
    ("خط‌بلند", "━━ {} ━━"),
    ("کادر گوشه‌دار", "┏ {} ┓"),
    ("کادر پایین", "┗ {} ┛"),
    ("شطرنجی", "▣ {} ▣"),
    ("چهارگوش", "▪ {} ▪"),
    ("لوزی", "♦ {} ♦"),
    ("دایرهٔ توپر", "● {} ●"),
    ("دایرهٔ توخالی", "○ {} ○"),
    ("مثلثی", "▲ {} ▲"),
    ("پیکان‌دار", "➳ {} ➳"),
    ("بال‌دار", "༺ {} ༻"),
    ("افسانه‌ای", "𓆩 {} 𓆪"),
    ("تاریک ۲", "☠ {} ☠"),
    ("جادویی", "⋆｡ {} ｡⋆"),
    ("قلب قرمز", "❤️ {} ❤️"),
    ("قلب آبی", "💙 {} 💙"),
    ("قلب سبز", "💚 {} 💚"),
    ("قلب زرد", "💛 {} 💛"),
    ("قلب بنفش", "💜 {} 💜"),
    ("درخشش", "💫 {} 💫"),
    ("ستاره رنگی", "🌟 {} 🌟"),
    ("تاج و تخت", "♕ {} ♕"),
    ("شمشیر", "⚔ {} ⚔"),
    ("شیر و خورشید", "🦁 {} 🦁"),
]


def font_variants(text):
    """Return 200 unique, input-preserving writing styles without numbered filler."""
    variants = []
    seen = set()
    for i, mapping in enumerate(FONT_MAPS):
        value = text.translate(mapping)
        if value and value not in seen:
            seen.add(value)
            variants.append((FONT_NAMES[i] if i < len(FONT_NAMES) else f"حروف ویژه {i+1}", value))

    outer = [
        "✦ {} ✦", "꧁ {} ꧂", "『 {} 』", "【 {} 】", "༺ {} ༻",
        "⚡ {} ⚡", "𓆩 {} 𓆪", "♛ {} ♛", "彡 {} 彡", "★彡 {} 彡★",
        "⫷ {} ⫸", "《 {} 》", "〈 {} 〉", "乂 {} 乂", "☾ {} ☽",
        "༒ {} ༒", "➳ {} ➳", "ღ {} ღ", "ツ {} ツ", "〆 {} 〆",
    ]
    inner = [
        "♡ {} ♡", "✧ {} ✧", "☯ {} ☯", "◇ {} ◇", "❀ {} ❀",
        "♜ {} ♜", "▰ {} ▰", "∞ {} ∞", "✵ {} ✵", "۞ {} ۞",
    ]
    for oi, outer_fmt in enumerate(outer):
        for ii, inner_fmt in enumerate(inner):
            value = outer_fmt.format(inner_fmt.format(text))
            if value in seen:
                continue
            seen.add(value)
            variants.append((f"ترکیب تزئینی {oi+1:02d}-{ii+1:02d}", value))
            if len(variants) == 200:
                return variants

    # A short or unusual input may collapse Unicode mappings. Never invent
    # numbered copies: return the genuine unique styles that can be produced.
    return variants


def convert_font(text, style=0):
    variants = font_variants(text)
    return variants[style % len(variants)][1]

