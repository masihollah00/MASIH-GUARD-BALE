"""Persistent non-wagering two-player chess for Bale groups.

Moves use standard UCI coordinates, e.g. «حرکت e2 e4» or «حرکت e7 e8 q».
The python-chess library validates every move and handles check, castling,
en-passant, promotion, checkmate and draw rules.
"""
import html
import json
import re
import sqlite3
import time
import uuid

import chess

from config import DB_PATH

FILES = "abcdefgh"


def _db():
    db = sqlite3.connect(str(DB_PATH), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS mg_chess_games(
        game_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, state TEXT NOT NULL,
        data TEXT NOT NULL, updated REAL NOT NULL
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_mg_chess_chat ON mg_chess_games(chat_id,state)")
    return db


def _save(gid, chat, state, data):
    with _db() as db:
        db.execute("""INSERT INTO mg_chess_games VALUES(?,?,?,?,?)
            ON CONFLICT(game_id) DO UPDATE SET state=excluded.state,
            data=excluded.data,updated=excluded.updated""",
            (gid, str(chat), state, json.dumps(data, ensure_ascii=False), time.time()))


def _get(gid):
    with _db() as db:
        row = db.execute("SELECT * FROM mg_chess_games WHERE game_id=?", (gid,)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["data"] = json.loads(item["data"])
    return item


def _active(chat):
    with _db() as db:
        row = db.execute("""SELECT * FROM mg_chess_games WHERE chat_id=?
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


def menu():
    return ("♟️ <b>شطرنج استاندارد | رقابت دونفره</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "یک رقابت کامل بر پایه قوانین استاندارد شطرنج؛ شامل حرکت قانونی مهره‌ها، کیش و مات، "
            "پات، قلعه‌رفتن، آن‌پاسان، ارتقای سرباز و امکان پیشنهاد تساوی.\n"
            "<i>این بازی صرفاً برای سرگرمی و رقابت دوستانه است و هیچ شرط‌بندی یا جایزه مالی ندارد.</i>")


def keyboard():
    return [[_btn("♟️ ساخت اتاق شطرنج", "chessg:start")]]


def _board_text(board):
    lines = ["<pre>    a  b  c  d  e  f  g  h"]
    for rank in range(7, -1, -1):
        pieces = []
        for file_no in range(8):
            piece = board.piece_at(chess.square(file_no, rank))
            pieces.append(piece.unicode_symbol() if piece else "·")
        lines.append(f"{rank + 1}   " + "  ".join(pieces))
    lines.append("    a  b  c  d  e  f  g  h</pre>")
    return "\n".join(lines)


def _status(data, board):
    white = html.escape(str(data["players"][0]["name"]))
    black = html.escape(str(data["players"][1]["name"]))
    side = "سفید" if board.turn == chess.WHITE else "سیاه"
    lines = [f"♟️ <b>شطرنج | سفید: {white}  •  سیاه: {black}</b>",
             f"نوبت: <b>{side}</b>"]
    if board.is_check():
        lines.append("⚠️ شاه در وضعیت کیش است.")
    return "\n".join(lines)


def _result(board):
    if board.is_checkmate():
        return "مات"
    if board.is_stalemate():
        return "پات؛ بازی مساوی شد"
    if board.is_insufficient_material():
        return "مهره کافی برای مات وجود ندارد؛ بازی مساوی شد"
    if board.is_fivefold_repetition():
        return "پنج‌بار تکرار وضعیت؛ بازی مساوی شد"
    if board.is_seventyfive_moves():
        return "قانون ۷۵ حرکت؛ بازی مساوی شد"
    if board.can_claim_draw():
        return "شرایط ادعای تساوی فراهم است؛ فرمان «ادعای تساوی شطرنج» را بفرست."
    return None


def start_game(bot, message):
    chat = message.get("chat") or {}
    actor = message.get("from") or message.get("from_user") or {}
    chat_id, uid = chat.get("id"), str(actor.get("id", ""))
    if chat.get("type") not in ("group", "supergroup") or not uid:
        _send(bot, chat_id, "♟️ شطرنج فقط در گروه قابل اجراست. لطفاً از داخل گروه موردنظر اتاق بازی را ایجاد کنید.")
        return True
    from moderation_service import ensure_group_trial
    if not ensure_group_trial(bot, message):
        return True
    if _active(chat_id):
        _send(bot, chat_id, "⚠️ یک رقابت شطرنج در این گروه فعال است. ابتدا بازی جاری را به پایان برسانید یا لغو کنید.")
        return True
    from games import _active as base_active
    from extended_games import _active as extended_active
    from advanced_board_games import _active as board_active
    from battleship_game import _active as battleship_active
    from mafia_engine import _active_for_chat as mafia_active
    if base_active(chat_id) or extended_active(chat_id) or board_active(chat_id) or battleship_active(chat_id) or mafia_active(chat_id):
        _send(bot, chat_id, "⚠️ ابتدا بازی فعال گروه را تمام کنید.")
        return True
    gid = uuid.uuid4().hex[:10]
    name = str(actor.get("first_name") or actor.get("username") or "بازیکن")[:32]
    data = {"creator": uid, "players": [{"id": uid, "name": name}], "draw_offer": None}
    _save(gid, chat_id, "lobby", data)
    _send(bot, chat_id,
          "♟️ <b>اتاق شطرنج ساخته شد</b>\n"
          "یک حریف وارد شود؛ سازنده پس از پیوستن بازیکن دوم بازی را آغاز می‌کند.\n"
          "سفید با «حرکت e2 e4» حرکت می‌کند؛ سیاه پس از آن نوبت دارد.",
          [[_btn("➕ پیوستن به اتاق", f"chessg:join:{gid}")],
           [_btn("▶️ آغاز بازی", f"chessg:begin:{gid}")]])
    return True


def handle_callback(bot, callback):
    raw = str(callback.get("data") or "")
    if not raw.startswith("chessg:"):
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
    if len(parts) == 2 and parts[1] == "start":
        return start_game(bot, {"chat": message.get("chat") or {}, "from": actor})
    if len(parts) != 3:
        return True
    gid, action = parts[2], parts[1]
    game = _get(gid)
    if not game or str(game["chat_id"]) != str(chat):
        _send(bot, chat, "اتاق شطرنج پیدا نشد یا مهلت اعتبار آن پایان یافته است. لطفاً اتاق تازه‌ای ایجاد کنید.")
        return True
    if time.time() - float(game["updated"]) > 6 * 60 * 60:
        _save(gid, chat, "expired", game["data"])
        _send(bot, chat, "⏳ زمان اتاق شطرنج به پایان رسیده است.")
        return True
    data = game["data"]
    if game["state"] not in ("lobby", "active"):
        _send(bot, chat, "این بازی پایان یافته است.")
        return True
    if action == "join" and game["state"] == "lobby":
        if any(str(p["id"]) == uid for p in data["players"]):
            return True
        if len(data["players"]) >= 2:
            _send(bot, chat, "ظرفیت اتاق تکمیل است؛ امکان پیوستن بازیکن دیگری وجود ندارد.")
            return True
        data["players"].append({"id": uid, "name": str(actor.get("first_name") or "بازیکن")[:32]})
        _save(gid, chat, "lobby", data)
        _send(bot, chat, "✅ حریف وارد شد؛ سازنده می‌تواند بازی را آغاز کند.")
        return True
    if action == "begin" and game["state"] == "lobby":
        if uid != str(data["creator"]):
            _send(bot, chat, "⛔ آغاز رقابت فقط در اختیار سازنده اتاق است.")
            return True
        if len(data["players"]) != 2:
            _send(bot, chat, "برای آغاز مسابقه، حضور دقیقاً دو بازیکن در اتاق ضروری است.")
            return True
        data["fen"] = chess.Board().fen()
        _save(gid, chat, "active", data)
        board = chess.Board(data["fen"])
        _send(bot, chat, _status(data, board) + "\n" + _board_text(board) +
              "\nحرکت: <code>حرکت e2 e4</code> | انصراف: <code>انصراف شطرنج</code>")
        return True
    return True


def _parse_move(text):
    match = re.fullmatch(r"حرکت\s+([a-h][1-8])\s+([a-h][1-8])(?:\s+([qrbn]))?", text.strip().casefold())
    if not match:
        return None
    source, target, promotion = match.groups()
    return source + target + (promotion or "")


def handle_message(bot, message):
    text = (message.get("text") or "").strip()
    lowered = text.casefold()
    if lowered in {"شطرنج", "شروع شطرنج"}:
        return start_game(bot, message)
    chat = message.get("chat") or {}
    actor = message.get("from") or message.get("from_user") or {}
    uid = str(actor.get("id", ""))
    game = _active(chat.get("id"))
    if not game:
        return False
    if lowered == "انصراف شطرنج":
        if uid != str(game["data"]["creator"]):
            _send(bot, chat.get("id"), "فقط سازنده اتاق می‌تواند بازی را لغو کند.")
            return True
        _save(game["game_id"], chat.get("id"), "cancelled", game["data"])
        _send(bot, chat.get("id"), "⛔ بازی شطرنج لغو شد.")
        return True
    if game["state"] != "active":
        return False
    data = game["data"]
    if uid not in {str(player["id"]) for player in data["players"]}:
        _send(bot, chat.get("id"), "این بازی فقط برای دو بازیکن ثبت‌شده است.")
        return True
    board = chess.Board(data["fen"])
    if lowered == "قبول تساوی شطرنج":
        if data.get("draw_offer") and uid != str(data["draw_offer"]):
            _save(game["game_id"], chat.get("id"), "finished", data)
            from game_hub_service import record_match
            record_match(game["game_id"], "chess", chat.get("id"), data["players"], draw=True)
            _send(bot, chat.get("id"), "🤝 پیشنهاد تساوی پذیرفته شد؛ بازی مساوی پایان یافت.")
        else:
            _send(bot, chat.get("id"), "پیشنهاد تساوی فعالی از حریف وجود ندارد.")
        return True
    if lowered == "رد تساوی شطرنج":
        if data.get("draw_offer") and uid != str(data["draw_offer"]):
            data["draw_offer"] = None
            _save(game["game_id"], chat.get("id"), "active", data)
            _send(bot, chat.get("id"), "پیشنهاد تساوی رد شد؛ بازی ادامه دارد.")
        else:
            _send(bot, chat.get("id"), "پیشنهاد قابل‌ردی وجود ندارد.")
        return True
    if lowered == "پیشنهاد تساوی شطرنج":
        data["draw_offer"] = uid
        _save(game["game_id"], chat.get("id"), "active", data)
        _send(bot, chat.get("id"), "🤝 پیشنهاد تساوی ثبت شد؛ حریف می‌تواند «قبول تساوی شطرنج» یا «رد تساوی شطرنج» بفرستد.")
        return True
    current_index = 0 if board.turn == chess.WHITE else 1
    if uid != str(data["players"][current_index]["id"]):
        if lowered.startswith("حرکت "):
            _send(bot, chat.get("id"), "⏳ هنوز نوبت شما نیست.")
            return True
        return False
    if lowered == "ادعای تساوی شطرنج":
        if board.can_claim_draw():
            _save(game["game_id"], chat.get("id"), "finished", data)
            from game_hub_service import record_match
            record_match(game["game_id"], "chess", chat.get("id"), data["players"], draw=True)
            _send(bot, chat.get("id"), "🤝 ادعای تساوی طبق قوانین پذیرفته شد.")
        else:
            _send(bot, chat.get("id"), "شرایط قانونی ادعای تساوی هنوز فراهم نیست.")
        return True
    uci = _parse_move(text)
    if not uci:
        if lowered.startswith("حرکت "):
            _send(bot, chat.get("id"), "ساختار فرمان حرکت معتبر نیست.\nنمونه حرکت: <code>حرکت e2 e4</code>\nارتقای سرباز: <code>حرکت e7 e8 q</code>")
            return True
        return False
    try:
        move = chess.Move.from_uci(uci)
    except ValueError:
        _send(bot, chat.get("id"), "مختصات حرکت معتبر نیست.")
        return True
    if move not in board.legal_moves:
        _send(bot, chat.get("id"), "❌ حرکت انتخاب‌شده با قوانین شطرنج سازگار نیست. لطفاً حرکت قانونی دیگری انتخاب کنید.")
        return True
    san = board.san(move)
    board.push(move)
    data["fen"] = board.fen()
    data["draw_offer"] = None
    outcome = _result(board)
    if board.is_checkmate():
        _save(game["game_id"], chat.get("id"), "finished", data)
        from game_hub_service import record_match
        record_match(game["game_id"], "chess", chat.get("id"), data["players"], [data["players"][current_index]["id"]])
        winner = data["players"][current_index]["name"]
        _send(bot, chat.get("id"), f"🏆 <b>{html.escape(str(winner))}</b> با حرکت <b>{san}</b> برنده شد؛ مات!\n" + _board_text(board))
        return True
    if outcome and not outcome.startswith("شرایط ادعای تساوی"):
        _save(game["game_id"], chat.get("id"), "finished", data)
        from game_hub_service import record_match
        record_match(game["game_id"], "chess", chat.get("id"), data["players"], draw=True)
        _send(bot, chat.get("id"), "🤝 " + outcome + "\n" + _board_text(board))
        return True
    _save(game["game_id"], chat.get("id"), "active", data)
    note = f"♟️ حرکت ثبت شد: <b>{san}</b>"
    if outcome:
        note += "\n" + html.escape(outcome)
    _send(bot, chat.get("id"), note + "\n" + _status(data, board) + "\n" + _board_text(board) +
          "\nحرکت بعدی را با قالب <code>حرکت e7 e5</code> ارسال کنید.")
    return True
