"""Advanced non-wagering multiplayer board games: Ludo and Snakes & Ladders."""
import html
import json
import random
import sqlite3
import time
import uuid

from config import DB_PATH

MAX_PLAYERS = 4
LUDO_FINISH = 57
LUDO_SAFE = {0, 8, 13, 21, 26, 34, 39, 47}
SNAKES_LADDERS = {
    4: 14, 9: 31, 20: 38, 28: 84, 40: 59, 51: 67,
    63: 81, 71: 91,
    17: 7, 54: 34, 62: 19, 64: 60, 87: 24,
    93: 73, 95: 75, 99: 78,
}
COLORS = ["🔴", "🔵", "🟢", "🟡"]


def _db():
    db = sqlite3.connect(str(DB_PATH), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS mg_board_games(
        game_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, kind TEXT NOT NULL,
        state TEXT NOT NULL, data TEXT NOT NULL, updated REAL NOT NULL
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_mg_board_chat ON mg_board_games(chat_id,state)")
    return db


def _save(gid, chat, kind, state, data):
    with _db() as db:
        db.execute("""INSERT INTO mg_board_games VALUES(?,?,?,?,?,?)
            ON CONFLICT(game_id) DO UPDATE SET state=excluded.state,
            data=excluded.data,updated=excluded.updated""",
            (gid, str(chat), kind, state, json.dumps(data, ensure_ascii=False), time.time()))


def _get(gid):
    with _db() as db:
        row = db.execute("SELECT * FROM mg_board_games WHERE game_id=?", (gid,)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["data"] = json.loads(item["data"])
    return item


def _active(chat):
    with _db() as db:
        row = db.execute("""SELECT * FROM mg_board_games
            WHERE chat_id=? AND state IN ('lobby','active') AND updated>?
            ORDER BY updated DESC LIMIT 1""", (str(chat), time.time() - 6 * 60 * 60)).fetchone()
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


def menu():
    return (
        "♟️ <b>بازی‌های رومیزی پیشرفته</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "لودو و ماروپله چندنفره با اتاق، نوبت‌بندی، حرکت مهره‌ها، "
        "قوانین برخورد و ثبت نتیجه. بدون شرط‌بندی و گروگذاری."
    )


def keyboard():
    return [
        [_btn("🎲 لودو ۲ تا ۴ نفره", "xbg:start:ludo"),
         _btn("🐍 مار و پله ۲ تا ۴ نفره", "xbg:start:snakes")],
    ]


def _global_track(player_index, progress):
    return (player_index * 13 + progress) % 52


def _render_ludo(game):
    d = game["data"]
    lines = ["🎲 <b>وضعیت لودو</b>"]
    for i, player in enumerate(d["players"]):
        positions = d["positions"][str(player["id"])]
        pieces = " ".join("🏁" if p == LUDO_FINISH else ("🏠" if p < 0 else str(p)) for p in positions)
        lines.append(f"{COLORS[i]} <b>{html.escape(str(player['name']))}</b>: {pieces}")
    lines.append("خانه: مهره خارج از مسیر | عدد: خانه مسیر | 🏁: پایان")
    return "\n".join(lines)


def _ludo_controls(game):
    d = game["data"]
    gid = game["game_id"]
    player = d["players"][d["turn"]]
    uid = str(player["id"])
    if d.get("rolled") is None:
        return [[_btn("🎲 انداختن تاس", f"xbg:roll:{gid}")]]
    roll = int(d["rolled"])
    positions = d["positions"][uid]
    moves = [i for i, pos in enumerate(positions)
             if (pos < 0 and roll == 6) or (0 <= pos < LUDO_FINISH and pos + roll <= LUDO_FINISH)]
    if not moves:
        return [[_btn("⏭️ رد نوبت", f"xbg:skip:{gid}")]]
    return [[_btn(f"مهره {i+1} ({'خانه' if positions[i] < 0 else positions[i]})",
                  f"xbg:move:{gid}:{i}") for i in moves]]


def _render_snakes(game):
    d = game["data"]
    lines = ["🐍 <b>وضعیت مار و پله</b>"]
    for i, player in enumerate(d["players"]):
        lines.append(f"{COLORS[i]} <b>{html.escape(str(player['name']))}</b>: خانه <b>{d['positions'][str(player['id'])]}</b>")
    lines.append("پله‌ها: " + "، ".join(f"{a}→{b}" for a, b in SNAKES_LADDERS.items() if b > a))
    lines.append("مارها: " + "، ".join(f"{a}→{b}" for a, b in SNAKES_LADDERS.items() if b < a))
    return "\n".join(lines)


def _turn_text(game):
    player = game["data"]["players"][game["data"]["turn"]]
    return f"نوبت {COLORS[game['data']['turn']]} <b>{html.escape(str(player['name']))}</b> است."


def start_game(bot, message, kind):
    chat = message.get("chat") or {}
    actor = message.get("from") or message.get("from_user") or {}
    chat_id = chat.get("id")
    uid = str(actor.get("id", ""))
    if kind not in ("ludo", "snakes"):
        return False
    if chat.get("type") not in ("group", "supergroup") or not uid:
        _send(bot, chat_id, "🎲 این بازی رومیزی فقط در گروه قابل اجراست. لطفاً از داخل گروه موردنظر اتاق بازی را بسازید.")
        return True
    from moderation_service import ensure_group_trial
    if not ensure_group_trial(bot, message):
        return True
    if _active(chat_id):
        _send(bot, chat_id, "⚠️ یک بازی رومیزی در این گروه در جریان است. ابتدا آن را به پایان برسانید یا لغو کنید.")
        return True
    from games import _active as base_active
    from extended_games import _active as extended_active
    from battleship_game import _active as battleship_active
    from chess_game import _active as chess_active
    from mafia_engine import _active_for_chat as mafia_active
    if base_active(chat_id) or extended_active(chat_id) or battleship_active(chat_id) or chess_active(chat_id) or mafia_active(chat_id):
        _send(bot, chat_id, "⚠️ ابتدا بازی فعال گروه را تمام کنید.")
        return True
    gid = uuid.uuid4().hex[:10]
    name = str(actor.get("first_name") or actor.get("username") or "بازیکن")[:32]
    data = {
        "creator": uid,
        "players": [{"id": uid, "name": name}],
        "turn": 0,
        "rolled": None,
        "positions": {uid: ([-1] * 4 if kind == "ludo" else 0)},
        "six_streak": 0,
        "last_roll": None,
    }
    _save(gid, chat_id, kind, "lobby", data)
    title = "لودو" if kind == "ludo" else "مار و پله"
    rules = (
        "هر بازیکن چهار مهره دارد؛ برای ورود هر مهره به مسیر باید ۶ بیاوری. "
        "با رسیدن دقیق به خانه ۵۷ برنده می‌شوی. برخورد با مهره حریف آن را به خانه برمی‌گرداند."
        if kind == "ludo" else
        "با تاس از خانه ۱ تا ۱۰۰ حرکت کنید؛ روی پله بالا می‌روید و روی سر مار پایین می‌آیید. "
        "برای رسیدن به ۱۰۰ باید عدد دقیق بیاورید."
    )
    _send(bot, chat_id,
          f"🎮 <b>اتاق {title} ساخته شد</b>\n{rules}\n\nبازیکنان: ۱/{MAX_PLAYERS}\n"
          "دو تا چهار نفر وارد شوند؛ سازنده بعد از پیوستن نفر دوم می‌تواند بازی را آغاز کند.",
          [[_btn("➕ پیوستن به اتاق", f"xbg:join:{gid}")],
           [_btn("▶️ شروع بازی", f"xbg:begin:{gid}")]])
    return True


def handle_callback(bot, callback):
    raw = str(callback.get("data") or "")
    if not raw.startswith("xbg:"):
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

    if len(parts) == 3 and parts[1] == "start":
        return start_game(bot, {"chat": message.get("chat") or {}, "from": actor}, parts[2])

    if len(parts) < 3:
        return True
    gid = parts[2]
    game = _get(gid)
    if not game or str(game["chat_id"]) != str(chat):
        _send(bot, chat, "اتاق بازی پیدا نشد یا دیگر فعال نیست. ممکن است اتاق منقضی یا قبلاً بسته شده باشد؛ یک اتاق تازه ایجاد کنید.")
        return True
    updated_at = game.get("updated")
    if updated_at is not None and time.time() - float(updated_at) > 6 * 60 * 60:
        _save(gid, chat, game["kind"], "expired", game["data"])
        _send(bot, chat, "⏳ زمان این اتاق به پایان رسیده است؛ برای ادامه، لطفاً اتاق بازی تازه‌ای ایجاد کنید.")
        return True
    if game["state"] not in ("lobby", "active"):
        _send(bot, chat, "این بازی پایان یافته است.")
        return True
    d = game["data"]
    action = parts[1]

    if action == "join" and game["state"] == "lobby":
        if any(str(p["id"]) == uid for p in d["players"]):
            return True
        if len(d["players"]) >= MAX_PLAYERS:
            _send(bot, chat, "ظرفیت این اتاق تکمیل شده است.")
            return True
        d["players"].append({"id": uid, "name": str(actor.get("first_name") or "بازیکن")[:32]})
        d["positions"][uid] = [-1] * 4 if game["kind"] == "ludo" else 0
        _save(gid, chat, game["kind"], "lobby", d)
        _send(bot, chat, f"✅ بازیکن اضافه شد: {len(d['players'])}/{MAX_PLAYERS}")
        return True

    if action == "begin" and game["state"] == "lobby":
        if uid != str(d["creator"]):
            _send(bot, chat, "⛔ آغاز بازی فقط در اختیار سازنده اتاق است.")
            return True
        if len(d["players"]) < 2:
            _send(bot, chat, "برای آغاز رقابت، حضور دست‌کم دو بازیکن در اتاق ضروری است.")
            return True
        d["turn"] = 0
        d["rolled"] = None
        _save(gid, chat, game["kind"], "active", d)
        if game["kind"] == "ludo":
            text = _render_ludo(game) + "\n\n" + _turn_text(game)
            rows = _ludo_controls(game)
        else:
            text = _render_snakes(game) + "\n\n" + _turn_text(game)
            rows = [[_btn("🎲 انداختن تاس", f"xbg:roll:{gid}")]]
        _send(bot, chat, text, rows)
        return True

    if game["state"] != "active":
        return True
    current = d["players"][d["turn"]]
    if uid != str(current["id"]):
        _send(bot, chat, "⏳ هنوز نوبت شما نیست.")
        return True

    if action == "roll":
        if d["rolled"] is not None:
            _send(bot, chat, "ابتدا حرکت همین تاس را انجام بده.")
            return True
        roll = random.randint(1, 6)
        d["rolled"] = roll
        d["last_roll"] = roll
        if game["kind"] == "ludo":
            if roll == 6:
                d["six_streak"] = int(d.get("six_streak", 0)) + 1
            else:
                d["six_streak"] = 0
            if d["six_streak"] >= 3:
                d["six_streak"] = 0
                d["rolled"] = None
                d["turn"] = (d["turn"] + 1) % len(d["players"])
                _save(gid, chat, game["kind"], "active", d)
                _send(bot, chat, "⛔ سه بار پیاپی ۶ آمد؛ نوبت از دست رفت.\n" + _render_ludo(game) + "\n\n" + _turn_text(game), _ludo_controls(game))
                return True
            positions = d["positions"][uid]
            moves = [i for i, pos in enumerate(positions)
                     if (pos < 0 and roll == 6) or (0 <= pos < LUDO_FINISH and pos + roll <= LUDO_FINISH)]
            if not moves:
                d["rolled"] = None
                d["six_streak"] = 0
                d["turn"] = (d["turn"] + 1) % len(d["players"])
                _save(gid, chat, game["kind"], "active", d)
                _send(bot, chat, f"🎲 عدد {roll} آمد؛ حرکت مجاز وجود نداشت.\n" + _render_ludo(game) + "\n\n" + _turn_text(game),
                      _ludo_controls(game))
                return True
            _save(gid, chat, game["kind"], "active", d)
            _send(bot, chat, f"🎲 عدد تاس: <b>{roll}</b>\n" + _render_ludo(game) + "\nمهره موردنظر را انتخاب کن.",
                  _ludo_controls(game))
        else:
            pos = int(d["positions"][uid])
            target = pos + roll
            if target > 100:
                d["rolled"] = None
                d["turn"] = (d["turn"] + 1) % len(d["players"])
                _save(gid, chat, game["kind"], "active", d)
                _send(bot, chat, f"🎲 عدد {roll} آمد؛ برای رسیدن به ۱۰۰ عدد دقیق لازم است.\n" + _render_snakes(game) + "\n\n" + _turn_text(game),
                      [[_btn("🎲 انداختن تاس", f"xbg:roll:{gid}")]])
                return True
            landing = SNAKES_LADDERS.get(target, target)
            d["positions"][uid] = landing
            d["rolled"] = None
            if landing == 100:
                _save(gid, chat, game["kind"], "finished", d)
                from game_hub_service import record_match
                record_match(gid, "snakes", chat, d["players"], [current["id"]])
                _send(bot, chat, f"🏆 <b>{html.escape(str(current['name']))}</b> برنده مار و پله شد!\n" + _render_snakes(game))
                return True
            d["turn"] = (d["turn"] + 1) % len(d["players"])
            _save(gid, chat, game["kind"], "active", d)
            jump = f"\n🪜 حرکت ویژه: {target} به {landing}" if target != landing else ""
            _send(bot, chat, f"🎲 {roll} آمد؛ مهره به خانه <b>{landing}</b> رسید.{jump}\n" +
                  _render_snakes(game) + "\n\n" + _turn_text(game),
                  [[_btn("🎲 انداختن تاس", f"xbg:roll:{gid}")]])
        return True

    if action == "skip":
        if game["kind"] != "ludo" or d["rolled"] is None:
            return True
        d["rolled"] = None
        d["six_streak"] = 0
        d["turn"] = (d["turn"] + 1) % len(d["players"])
        _save(gid, chat, game["kind"], "active", d)
        _send(bot, chat, _render_ludo(game) + "\n\n" + _turn_text(game), _ludo_controls(game))
        return True

    if action == "move" and game["kind"] == "ludo" and len(parts) == 4:
        if d["rolled"] is None:
            return True
        try:
            token = int(parts[3])
        except ValueError:
            return True
        if token not in range(4):
            return True
        roll = int(d["rolled"])
        positions = d["positions"][uid]
        pos = positions[token]
        if pos < 0:
            if roll != 6:
                return True
            new_pos = 0
        else:
            new_pos = pos + roll
            if new_pos > LUDO_FINISH:
                return True
        positions[token] = new_pos
        captured = []
        player_index = d["turn"]
        global_square = _global_track(player_index, new_pos) if new_pos < 52 else None
        if global_square is not None and global_square not in LUDO_SAFE:
            for other_index, other in enumerate(d["players"]):
                other_id = str(other["id"])
                if other_id == uid:
                    continue
                other_positions = d["positions"][other_id]
                for index, other_pos in enumerate(other_positions):
                    if 0 <= other_pos < 52 and _global_track(other_index, other_pos) == global_square:
                        other_positions[index] = -1
                        captured.append(other["name"])
        won = all(p == LUDO_FINISH for p in positions)
        extra_turn = roll == 6 and not won
        d["rolled"] = None
        if won:
            _save(gid, chat, game["kind"], "finished", d)
            from game_hub_service import record_match
            record_match(gid, "ludo", chat, d["players"], [current["id"]])
            _send(bot, chat, f"🏆 <b>{html.escape(str(current['name']))}</b> برنده لودو شد!\n" + _render_ludo(game))
            return True
        if not extra_turn:
            d["turn"] = (d["turn"] + 1) % len(d["players"])
        _save(gid, chat, game["kind"], "active", d)
        note = "💥 مهره حریف به خانه برگشت: " + "، ".join(captured) if captured else ""
        _send(bot, chat, (note + "\n" if note else "") + _render_ludo(game) + "\n\n" + _turn_text(game),
              _ludo_controls(game))
        return True
    return True


def handle_message(bot, message):
    text = (message.get("text") or "").strip().casefold()
    mapping = {
        "لودو": "ludo", "شروع لودو": "ludo",
        "مار و پله": "snakes", "ماروپله": "snakes", "شروع مار و پله": "snakes",
    }
    kind = mapping.get(text)
    if not kind:
        return False
    return start_game(bot, message, kind)
