"""Generate original, non-graphic Mafia phase illustrations locally."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from config import DB_PATH

ART_DIR = Path(DB_PATH).parent / "mafia_art"
ART_DIR.mkdir(parents=True, exist_ok=True)

LABELS = {
    "role": "SECRET ROLE",
    "night": "THE CITY SLEEPS",
    "dawn": "A NEW DAWN",
    "day": "THE TOWN SPEAKS",
    "vote": "THE FINAL VOTE",
    "verdict": "THE VERDICT",
    "result": "GAME OVER",
}
PALETTES = {
    "role": ((18, 12, 35), (86, 45, 93), (226, 184, 116)),
    "night": ((5, 10, 25), (23, 39, 67), (171, 183, 212)),
    "dawn": ((22, 23, 45), (116, 72, 82), (246, 191, 128)),
    "day": ((19, 28, 43), (64, 83, 91), (222, 194, 139)),
    "vote": ((17, 13, 30), (77, 42, 63), (230, 182, 111)),
    "verdict": ((12, 16, 29), (63, 53, 67), (237, 202, 139)),
    "result": ((11, 18, 31), (74, 58, 84), (243, 204, 132)),
}


def _font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for item in candidates:
        try:
            return ImageFont.truetype(item, size)
        except OSError:
            pass
    return ImageFont.load_default()


def make_stage_art(stage):
    stage = stage if stage in LABELS else "night"
    path = ART_DIR / f"{stage}.jpg"
    if path.exists():
        return str(path)
    w, h = 1200, 675
    top, bottom, gold = PALETTES[stage]
    img = Image.new("RGB", (w, h))
    pix = img.load()
    for y in range(h):
        t = y / max(1, h - 1)
        color = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        for x in range(w):
            pix[x, y] = color
    draw = ImageDraw.Draw(img, "RGBA")

    # Moon / spotlight and atmospheric glow.
    cx, cy = (930, 170) if stage in ("night", "role") else (940, 185)
    for radius, alpha in ((190, 18), (145, 25), (100, 34)):
        draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), fill=(*gold, alpha))
    draw.ellipse((cx-72, cy-72, cx+72, cy+72), fill=(*gold, 225))
    if stage in ("night", "role"):
        draw.ellipse((cx-42, cy-85, cx+92, cy+48), fill=(*bottom, 255))

    # Layered skyline.
    for i in range(18):
        x = i * 72 - 10
        bh = 125 + ((i * 47) % 190)
        y = h - bh
        draw.rectangle((x, y, x+58, h), fill=(7, 9, 18, 225))
        for wy in range(y+22, h-18, 34):
            for wx in range(x+12, x+52, 20):
                if (wx + wy + i) % 3:
                    draw.rectangle((wx, wy, wx+7, wy+12), fill=(*gold, 95))

    # Three anonymous, non-violent silhouettes.
    for x, scale in ((270, 1.0), (430, 1.2), (610, .92)):
        head = int(33 * scale)
        body = int(150 * scale)
        draw.ellipse((x-head, h-body-head*2, x+head, h-body), fill=(5, 6, 12, 255))
        draw.polygon([
            (x-head*2, h-body+5), (x+head*2, h-body+5),
            (x+head*3, h), (x-head*3, h)
        ], fill=(5, 6, 12, 255))

    # Framing and typography.
    draw.rounded_rectangle((38, 38, w-38, h-38), radius=28, outline=(*gold, 210), width=3)
    draw.rounded_rectangle((58, 58, w-58, h-58), radius=22, outline=(255,255,255,45), width=1)
    title = LABELS[stage]
    font = _font(58, True)
    bbox = draw.textbbox((0, 0), title, font=font)
    tw = bbox[2] - bbox[0]
    draw.text(((w-tw)//2, 475), title, font=font, fill=(*gold, 255), stroke_width=1, stroke_fill=(0,0,0,100))
    sub = "MASIH GUARD  •  『 Masih Hackring 』"
    sf = _font(23, False)
    sb = draw.textbbox((0,0), sub, font=sf)
    draw.text(((w-(sb[2]-sb[0]))//2, 555), sub, font=sf, fill=(242,235,222,230))
    img = img.filter(ImageFilter.GaussianBlur(0.25))
    img.save(path, "JPEG", quality=91, optimize=True)
    return str(path)
