"""Persistent, non-wagering two-player Battleship for Bale groups."""
import html
import json
import random
import sqlite3
import time
import uuid

from config import DB_PATH

SIZE = 5
FLEETS = (3, 2, 2)


def _db():
    db = sqlite3.connect(str(DB_PATH), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS mg_battleship(
        game_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, state TEXT NOT NULL,
        data TEXT NOT NULL, updated REAL NOT NULL
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_mg_battleship_chat ON mg_battleship(chat_id,state)")
    return db


def _save(gid, chat, state, data):
    with _db() as db:
        db.execute("""INSERT INTO mg_battleship VALUES(?,?,?,?,?)
            ON CONFLICT(game_id) DO UPDATE SET state=excluded.state,
            data=excluded.data,updated=excluded.updated""",
            (gid, str(chat), state, json.dumps(data, ensure_ascii=False), time.time()))


def _get(gid):
    with _db() as db:
        row = db.execute("SELECT * FROM mg_battleship WHERE game_id=?", (gid,)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["data"] = json.loads(item["data"])
    return item


def _active(chat):
    with _db() as db:
        row = db.execute("""SELECT * FROM mg_battleship WHERE chat_id=?
            AND state IN ('lobby','active') AND updated>? ORDER BY updated DESC LIMIT 1""",
            (str(chat), time.time() - 6 * 60 * 60)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["data"] = json.loads(item["data"])
    return item


def _send(bot, chat, text, rows=None):
    kwargs = {"parse_mode": "HTML"}
    if rows:
        kwargs["reply_markup"] = {"inline_keyboard": rows}
    return bot.send_message(chat, text, **kwargs)


def _btn(label, data):
    return {"text": label, "callback_data": data}


def _fleet():
    occupied = set()
    for length in FLEETS:
        while True:
            horizontal = bool(random.getrandbits(1))
            row, col = random.randrange(SIZE), random.randrange(SIZE)
            cells = [(row, col + i) for i in range(length)] if horizontal else [(row + i, col) for i in range(length)]
            if all(0 <= r < SIZE and 0 <= c < SIZE and (r, c) not in occupied for r, c in cells):
                occupied.update(cells)
                break
    return sorted([r * SIZE + c for r, c in occupied])


def menu():
    return ("🚢 <b>نبرد دریایی | رقابت دونفره</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "ناوگان خود را پنهان کنید و با انتخاب مختصات، موقعیت ناوگان حریف را کشف کنید. "
            "سامانه اصابت‌ها، خطاها و نوبت هر فرمانده را ثبت می‌کند.\n"
            "<i>این بازی صرفاً رقابتی و سرگرمی است و هیچ شرط‌بندی یا جایزه مالی ندارد.</i>")


def keyboard():
    return [[_btn("🚢 ساخت اتاق نبرد دریایی", "bsh:start")]]


def start_game(bot, message):
    chat = message.get("chat") or {}
    actor = message.get("from") or message.get("from_user") or {}
    chat_id, uid = chat.get("id"), str(actor.get("id", ""))
    if chat.get("type") not in ("group", "supergroup") or not uid:
        _send(bot, chat_id, "🚢 نبرد دریایی فقط در گروه قابل اجراست. لطفاً از داخل گروه موردنظر اتاق بازی را ایجاد کنید.")
        return True
    from moderation_service import ensure_group_trial
    if not ensure_group_trial(bot, message):
        return True
    if _active(chat_id):
        _send(bot, chat_id, "⚠️ یک اتاق نبرد دریایی در این گروه فعال است. ابتدا همان رقابت را به پایان برسانید یا لغو کنید.")
        return True
    from games import _active as base_active
    from extended_games import _active as extended_active
    from advanced_board_games import _active as board_active
    from chess_game import _active as chess_active
    from mafia_engine import _active_for_chat as mafia_active
    if base_active(chat_id) or extended_active(chat_id) or board_active(chat_id) or chess_active(chat_id) or mafia_active(chat_id):
        _send(bot, chat_id, "⚠️ ابتدا بازی فعال گروه را تمام کنید.")
        return True
    gid = uuid.uuid4().hex[:10]
    name = str(actor.get("first_name") or actor.get("username") or "فرمانده")[:32]
    data = {"creator": uid, "players": [{"id": uid, "name": name}],
            "turn": 0, "fleets": {}, "shots": {}, "hits": {}}
    _save(gid, chat_id, "lobby", data)
    _send(bot, chat_id,
          "🚢 <b>اتاق نبرد دریایی ساخته شد</b>\n"
          "دو فرمانده در صفحه ۵×۵ رقابت می‌کنند. ناوگان هر نفر به‌صورت محرمانه و تصادفی چیده می‌شود.\n"
          "بازیکن دوم وارد شود؛ سپس سازنده بازی را آغاز کند.",
          [[_btn("➕ پیوستن به نبرد", f"bsh:join:{gid}")],
           [_btn("▶️ آغاز نبرد", f"bsh:begin:{gid}")]])
    return True


def _board(data, shooter_id, gid):
    shots = set(data["shots"].get(shooter_id, []))
    hits = set(data["hits"].get(shooter_id, []))
    rows = []
    for r in range(SIZE):
        row = []
        for c in range(SIZE):
            cell = r * SIZE + c
            label = "💥" if cell in hits else ("·" if cell in shots else "🌊")
            row.append(_btn(label, f"bsh:fire:{gid}:{cell}"))
        rows.append(row)
    return rows


def _status(game):
    d = game["data"]
    lines = ["🚢 <b>وضعیت نبرد دریایی</b>"]
    for i, p in enumerate(d["players"]):
        pid = str(p["id"])
        hits = len(d["hits"].get(pid, []))
        shots = len(d["shots"].get(pid, []))
        lines.append(f"{'🔴' if i == 0 else '🔵'} {html.escape(str(p['name']))}: {hits} اصابت از {shots} شلیک")
    current = d["players"][d["turn"]]
    lines.append(f"\n🎯 نوبت فرمانده <b>{html.escape(str(current['name']))}</b> است.")
    lines.append("🌊 شلیک‌نشده | · خطا | 💥 اصابت")
    return "\n".join(lines)


def handle_callback(bot, callback):
    raw = str(callback.get("data") or "")
    if not raw.startswith("bsh:"):
        return False
    actor = callback.get("from") or callback.get("from_user") or {}
    uid = str(actor.get("id", ""))
    message = callback.get("message") or {}
    chat = (message.get("chat") or {}).get("id")
    parts = raw.split(":")
    try:
        bot.answer_callback(callback.get("id"), "درخواست بررسی شد")
    except Exception:
        pass
    if parts[1] == "start":
        return start_game(bot, {"chat": message.get("chat") or {}, "from": actor})
    if len(parts) < 3:
        return True
    gid = parts[2]
    game = _get(gid)
    if not game or str(game["chat_id"]) != str(chat):
        _send(bot, chat, "اتاق نبرد پیدا نشد یا مهلت اعتبار آن به پایان رسیده است. لطفاً اتاق تازه‌ای ایجاد کنید.")
        return True
    if time.time() - float(game["updated"]) > 6 * 60 * 60:
        _save(gid, chat, "expired", game["data"])
        _send(bot, chat, "⏳ زمان اتاق به پایان رسیده است.")
        return True
    d, action = game["data"], parts[1]
    if game["state"] not in ("lobby", "active"):
        _send(bot, chat, "این نبرد پایان یافته است.")
        return True
    if action == "join" and game["state"] == "lobby":
        if any(str(p["id"]) == uid for p in d["players"]):
            return True
        if len(d["players"]) >= 2:
            _send(bot, chat, "ظرفیت این اتاق تکمیل شده است و امکان پذیرش بازیکن دیگری وجود ندارد.")
            return True
        d["players"].append({"id": uid, "name": str(actor.get("first_name") or "فرمانده")[:32]})
        _save(gid, chat, "lobby", d)
        _send(bot, chat, "✅ فرمانده دوم وارد شد؛ سازنده می‌تواند نبرد را آغاز کند.")
        return True
    if action == "begin" and game["state"] == "lobby":
        if uid != str(d["creator"]):
            _send(bot, chat, "⛔ آغاز نبرد فقط در اختیار سازنده اتاق است.")
            return True
        if len(d["players"]) != 2:
            _send(bot, chat, "برای آغاز نبرد، حضور دقیقاً دو فرمانده در اتاق ضروری است.")
            return True
        for p in d["players"]:
            pid = str(p["id"])
            d["fleets"][pid] = _fleet()
            d["shots"][pid] = []
            d["hits"][pid] = []
        _save(gid, chat, "active", d)
        target = str(d["players"][1]["id"])
        _send(bot, chat, _status({"data": d}) + "\n\nمختصات ناوگان حریف را انتخاب کن.", _board(d, str(d["players"][0]["id"]), gid))
        return True
    if game["state"] != "active":
        return True
    current = d["players"][d["turn"]]
    if uid != str(current["id"]):
        _send(bot, chat, "⏳ هنوز نوبت شما نیست.")
        return True
    if action != "fire" or len(parts) != 4:
        return True
    try:
        cell = int(parts[3])
    except ValueError:
        return True
    if not 0 <= cell < SIZE * SIZE:
        return True
    opponent = d["players"][1 - d["turn"]]
    opponent_id = str(opponent["id"])
    if cell in d["shots"][uid]:
        _send(bot, chat, "این خانه قبلاً هدف قرار گرفته؛ مختصات دیگری انتخاب کن.")
        return True
    d["shots"][uid].append(cell)
    hit = cell in d["fleets"][opponent_id]
    if hit:
        d["hits"][uid].append(cell)
    won = len(d["hits"][uid]) == sum(FLEETS)
    if won:
        _save(gid, chat, "finished", d)
        from game_hub_service import record_match
        record_match(gid, "battleship", chat, d["players"], [current["id"]])
        _send(bot, chat, f"🏆 <b>{html.escape(str(current['name']))}</b> ناوگان حریف را پیدا کرد و برنده نبرد دریایی شد!\n"
              + _status({"data": d}))
        return True
    if not hit:
        d["turn"] = 1 - d["turn"]
    _save(gid, chat, "active", d)
    note = "💥 اصابت موفق! یک نوبت دیگر داری." if hit else "🌊 شلیک به آب خورد؛ نوبت به فرمانده بعدی رسید."
    next_shooter = str(d["players"][d["turn"]]["id"])
    _send(bot, chat, note + "\n" + _status({"data": d}) + "\n\nمختصات را انتخاب کن.", _board(d, next_shooter, gid))
    return True


def handle_message(bot, message):
    text = (message.get("text") or "").strip().casefold()
    if text in {"نبرد دریایی", "شروع نبرد دریایی", "کشتی جنگی"}:
        return start_game(bot, message)
    return False
