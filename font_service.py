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
    """Return up to 200 distinct decorative styles; Persian is decorated rather than remapped."""
    variants=[]
    has_persian = bool(re.search(r"[\u0600-\u06ff]", text))
    for i, mapping in enumerate(FONT_MAPS):
        name = FONT_NAMES[i] if i < len(FONT_NAMES) else f"سبک {i+1}"
        converted = text.translate(mapping)
        if has_persian and i < len(FONT_WRAPPERS):
            wrapper_name, wrapper = FONT_WRAPPERS[i]
            converted = wrapper.format(converted)
            name = f"{name} + {wrapper_name}"
        variants.append((name, converted))
    for name, wrapper in FONT_WRAPPERS + EXTRA_FONT_WRAPPERS:
        variants.append((name, wrapper.format(text)))
    # Build 100 additional combinations so there are actually 200 results, not just a label.
    outer = ["✦ {} ✦", "꧁ {} ꧂", "『 {} 』", "【 {} 】", "༺ {} ༻", "⚡ {} ⚡", "𓆩 {} 𓆪", "♛ {} ♛", "彡 {} 彡", "★彡 {} 彡★"]
    inner = ["♡ {} ♡", "✧ {} ✧", "☾ {} ☽", "◇ {} ◇", "༒ {} ༒", "❀ {} ❀", "➳ {} ➳", "♜ {} ♜", "▰ {} ▰", "∞ {} ∞"]
    for oi, outer_fmt in enumerate(outer):
        for ii, inner_fmt in enumerate(inner):
            styled = outer_fmt.format(inner_fmt.format(text))
            variants.append((f"ترکیبی فانتزی {oi*10+ii+101}", styled))
    # De-duplicate output while retaining the first descriptive label.
    result=[]; seen=set()
    for name, value in variants:
        if value not in seen:
            seen.add(value); result.append((name, value))
        if len(result) >= 200: break
    # Guarantee exactly 200 unique choices even when a short Persian input makes
    # some decorative wrappers visually identical.
    serial = 1
    while len(result) < 200:
        value = f"『{serial:03d}』 {text} 『{serial:03d}』"
        serial += 1
        if value in seen: continue
        seen.add(value)
        result.append((f"قاب شماره‌دار {serial-1}", value))
    return result

def convert_font(text, style=0):
    variants = font_variants(text)
    return variants[style % len(variants)][1]

