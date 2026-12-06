"""Non-wagering arcade mini-games. No bets, chips, deposits, cash-outs or prizes."""
import json
import random
import sqlite3
import time
import uuid
from config import DB_PATH

GAMES = [
    ("blackjack", "🂡 بلک‌جک تمرینی", "جمع کارت‌ها را به ۲۱ نزدیک کن"),
    ("poker", "🃏 پوکر نمایشی", "ترکیب کارت‌ها را با حریف مقایسه کن"),
    ("roulette", "🎡 رولت رنگی", "رنگ چرخ را پیش‌بینی کن؛ بدون شرط"),
    ("baccarat", "♦️ باکارات آموزشی", "برنده دست نمایشی را حدس بزن"),
    ("dice", "🎲 چالش تاس", "بالاتر یا پایین‌تر را انتخاب کن"),
    ("craps", "🎲 کرپس آموزشی", "نتیجه پرتاب دو تاس را پیش‌بینی کن"),
    ("slots", "🎰 اسلات نمادها", "سه نماد را بچرخان و الگو را ببین"),
    ("wheel", "🌈 گردونه شانس", "رنگ بعدی گردونه را حدس بزن"),
    ("mines", "💎 میدان امن", "خانه امن را از میان گزینه‌ها پیدا کن"),
    ("sports", "🏟️ پیش‌بینی تمرینی", "نتیجه یک مسابقه خیالی را حدس بزن"),
]

def _db():
    db = sqlite3.connect(str(DB_PATH), timeout=30)
    db.execute("""CREATE TABLE IF NOT EXISTS mg_arcade_xp(
        user_id TEXT PRIMARY KEY, xp INTEGER NOT NULL DEFAULT 0,
        games INTEGER NOT NULL DEFAULT 0, wins INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE TABLE IF NOT EXISTS mg_arcade_rounds(
        round_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, game TEXT NOT NULL,
        state TEXT NOT NULL, data TEXT NOT NULL, created REAL NOT NULL)""")
    return db

def _send(bot, chat, text, rows=None):
    kw = {"parse_mode": "HTML"}
    if rows:
        kw["reply_markup"] = {"inline_keyboard": rows}
    return bot.send_message(chat, text, **kw)

def _btn(label, data):
    return {"text": label, "callback_data": data}

def menu_text():
    return ("🎮 <b>آرکید امتیازی MASIH GUARD</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "۱۰ بازی تمرینی و سرگرمی؛ بدون پول، شرط، چیپ قابل‌معامله یا جایزه نقدی. "
            "فقط امتیاز تجربه و رکورد شخصی دریافت می‌کنی.")

def keyboard():
    rows = []
    for i in range(0, len(GAMES), 2):
        rows.append([_btn(GAMES[i][1], "arc:new:" + GAMES[i][0])] +
                    ([_btn(GAMES[i+1][1], "arc:new:" + GAMES[i+1][0])] if i+1 < len(GAMES) else []))
    rows.append([_btn("🏅 رکورد و امتیازهای من", "arc:profile")])
    rows.append([_btn("↩️ بازگشت", "mg:games")])
    return rows

def _new_round(bot, chat, uid, kind):
    rid = uuid.uuid4().hex[:10]
    labels = {g[0]: g[1] for g in GAMES}
    data = {}
    if kind == "blackjack":
        data = {"cards": [random.randint(2,11), random.randint(2,11)]}
        prompt = f"🂡 <b>بلک‌جک تمرینی</b>\nکارت‌های تو: {data['cards']} | مجموع: {sum(data['cards'])}\nمی‌خواهی کارت بگیری یا توقف کنی؟"
        rows = [[_btn("➕ کارت", f"arc:act:{rid}:hit"), _btn("✋ توقف", f"arc:act:{rid}:stand")]]
    elif kind == "poker":
        data = {"you": random.randint(2,14), "dealer": random.randint(2,14)}
        prompt = "🃏 <b>پوکر نمایشی</b>\nیک کارت نمادین برای تو و حریف پخش شده. مقایسه را اجرا کن."
        rows = [[_btn("🃏 رو کردن کارت‌ها", f"arc:act:{rid}:reveal")]]
    elif kind in ("roulette", "wheel"):
        data = {"result": random.choice(["قرمز", "سیاه", "سبز"])}
        prompt = ("🎡 <b>رولت رنگی تمرینی</b>\nرنگ گردونه را انتخاب کن." if kind == "roulette" else "🌈 <b>گردونه رنگی</b>\nرنگ بعدی را حدس بزن.")
        rows = [[_btn(x, f"arc:act:{rid}:{x}") for x in ("قرمز", "سیاه", "سبز")]]
    elif kind == "baccarat":
        data = {"result": random.choice(["بازیکن", "بانکدار", "مساوی"])}
        prompt = "♦️ <b>باکارات آموزشی</b>\nفقط نتیجه دست نمایشی را حدس بزن."
        rows = [[_btn(x, f"arc:act:{rid}:{x}") for x in ("بازیکن", "بانکدار", "مساوی")]]
    elif kind == "dice":
        data = {"value": random.randint(1,6)}
        prompt = "🎲 <b>چالش تاس</b>\nنتیجه تاس بیشتر از ۳ می‌شود یا کمتر؟"
        rows = [[_btn("بیشتر از ۳", f"arc:act:{rid}:high"), _btn("۳ یا کمتر", f"arc:act:{rid}:low")]]
    elif kind == "craps":
        data = {"value": random.randint(2,12)}
        prompt = "🎲 <b>کرپس آموزشی</b>\nمجموع دو تاس را پیش‌بینی کن."
        rows = [[_btn("۲ تا ۶", f"arc:act:{rid}:low"), _btn("۷", f"arc:act:{rid}:seven"), _btn("۸ تا ۱۲", f"arc:act:{rid}:high")]]
    elif kind == "slots":
        data = {"symbols": [random.choice(["🍒","⭐","🔔","🍋"]) for _ in range(3)]}
        prompt = "🎰 <b>اسلات نمادها</b>\nسه نماد نمایشی را بچرخان."
        rows = [[_btn("▶️ نمایش نمادها", f"arc:act:{rid}:spin")]]
    elif kind == "mines":
        data = {"safe": random.randint(1,5)}
        prompt = "💎 <b>میدان امن</b>\nیکی از پنج خانه را انتخاب کن؛ این فقط یک معمای شانسی بدون امتیاز منفی است."
        rows = [[_btn(str(i), f"arc:act:{rid}:{i}") for i in range(1,6)]]
    else:
        data = {"result": random.choice(["میزبان", "مساوی", "میهمان"])}
        prompt = "🏟️ <b>پیش‌بینی تمرینی</b>\nنتیجه یک مسابقه خیالی را حدس بزن."
        rows = [[_btn(x, f"arc:act:{rid}:{x}") for x in ("میزبان", "مساوی", "میهمان")]]
    with _db() as db:
        db.execute("INSERT INTO mg_arcade_rounds VALUES(?,?,?,?,?,?)",
                   (rid, str(uid), kind, "active", json.dumps(data, ensure_ascii=False), time.time()))
    _send(bot, chat, prompt + "\n\n<i>این بازی هیچ ورودی یا جایزه مالی ندارد.</i>", rows)

def launch_game(bot, message, kind):
    """Launch one allowlisted arcade round from a verified group mini-app request."""
    if kind not in {g[0] for g in GAMES}:
        raise ValueError("unknown arcade game")
    chat = message.get("chat") or {}
    actor = message.get("from") or message.get("from_user") or {}
    if chat.get("type") not in ("group", "supergroup"):
        return False
    if chat.get("id") is None or actor.get("id") is None:
        return False
    _new_round(bot, chat["id"], actor["id"], kind)
    return True


def handle_callback(bot, callback):
    raw = str(callback.get("data") or "")
    if not raw.startswith("arc:"):
        return False
    actor = callback.get("from") or callback.get("from_user") or {}
    uid = str(actor.get("id", ""))
    msg = callback.get("message") or {}
    chat = (msg.get("chat") or {}).get("id")
    try:
        bot.answer_callback(callback.get("id"), "ثبت شد")
    except Exception:
        pass
    parts = raw.split(":")
    if parts[1] == "profile":
        with _db() as db:
            row = db.execute("SELECT xp,games,wins FROM mg_arcade_xp WHERE user_id=?", (uid,)).fetchone()
        xp, games, wins = row if row else (0,0,0)
        _send(bot, chat, f"🏅 <b>رکورد آرکید تو</b>\nXP: <b>{xp}</b>\nبازی‌ها: {games}\nنتیجه‌های موفق: {wins}\nXP فقط امتیاز پیشرفت است و قابل خرید، انتقال یا تبدیل نیست.")
        return True
    if parts[1] == "new" and len(parts) == 3:
        if parts[2] not in {g[0] for g in GAMES}:
            return True
        _new_round(bot, chat, uid, parts[2])
        return True
    if parts[1] != "act" or len(parts) < 4:
        return True
    rid, choice = parts[2], ":".join(parts[3:])
    with _db() as db:
        row = db.execute("SELECT user_id,game,state,data FROM mg_arcade_rounds WHERE round_id=?", (rid,)).fetchone()
        if not row or str(row[0]) != uid or row[2] != "active":
            return True
        kind, data = row[1], json.loads(row[3])
        win = False
        detail = ""
        if kind == "blackjack":
            if choice == "hit":
                data["cards"].append(random.randint(2,11))
                total = sum(data["cards"])
                win = total == 21
                detail = f"کارت جدید: {data['cards'][-1]} | مجموع: {total}. " + ("به ۲۱ رسیدی!" if win else ("مجموع از ۲۱ گذشت." if total > 21 else "این دور تمام شد؛ برای امتیاز بیشتر دوباره بازی کن."))
            else:
                total = sum(data["cards"]); win = 17 <= total <= 21
                detail = f"مجموع نهایی تو {total} است."
        elif kind == "poker":
            win = data["you"] > data["dealer"]
            detail = f"کارت تو: {data['you']} | حریف: {data['dealer']}."
        elif kind in ("roulette","wheel","baccarat","sports"):
            actual = data["result"]
            win = choice == actual
            detail = f"نتیجه: <b>{actual}</b>."
        elif kind == "dice":
            actual = data["value"]; win = (choice == "high" and actual > 3) or (choice == "low" and actual <= 3)
            detail = f"عدد تاس: <b>{actual}</b>."
        elif kind == "craps":
            actual = data["value"]; win = (choice == "low" and 2 <= actual <= 6) or (choice == "seven" and actual == 7) or (choice == "high" and 8 <= actual <= 12)
            detail = f"مجموع تاس‌ها: <b>{actual}</b>."
        elif kind == "slots":
            win = len(set(data["symbols"])) == 1
            detail = "نمادها: " + " ".join(data["symbols"]) + (" — سه نماد یکسان!" if win else "")
        elif kind == "mines":
            win = int(choice) == int(data["safe"])
            detail = "خانه امن: <b>" + str(data["safe"]) + "</b>."
        xp = 5 if win else 1
        db.execute("UPDATE mg_arcade_rounds SET state='finished' WHERE round_id=?", (rid,))
        db.execute("""INSERT INTO mg_arcade_xp(user_id,xp,games,wins) VALUES(?,?,1,?)
            ON CONFLICT(user_id) DO UPDATE SET xp=xp+excluded.xp,games=games+1,wins=wins+excluded.wins""",
            (uid, xp, 1 if win else 0))
    _send(bot, chat, ("🏆 نتیجه موفق! " if win else "🎮 دور تمرینی ثبت شد. ") +
          detail + f"\n⭐ +{xp} امتیاز تجربه | بدون پول و شرط‌بندی")
    return True
