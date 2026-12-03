"""No-stakes arcade games for MASIH GUARD BALE.
All points are virtual entertainment scores: no deposits, wagers, purchases or cash-out.
"""
import html
import json
import random
import sqlite3
import time
import uuid
from contextlib import contextmanager

from config import DB_PATH


def _db():
    db = sqlite3.connect(str(DB_PATH), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS mg_arcade_games (
        game_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, user_id TEXT NOT NULL,
        user_name TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
        data TEXT NOT NULL, updated REAL NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS mg_arcade_scores (
        user_id TEXT PRIMARY KEY, user_name TEXT NOT NULL,
        points INTEGER NOT NULL DEFAULT 0, rounds INTEGER NOT NULL DEFAULT 0,
        updated REAL NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_arcade_scores ON mg_arcade_scores(points DESC)")
    return db


@contextmanager
def _conn():
    db = _db()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _save(gid, chat, uid, name, kind, status, data):
    with _conn() as db:
        db.execute("""INSERT INTO mg_arcade_games VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(game_id) DO UPDATE SET status=excluded.status,
        data=excluded.data,updated=excluded.updated""",
        (gid, str(chat), str(uid), name, kind, status,
         json.dumps(data, ensure_ascii=False), time.time()))


def _get(gid):
    with _db() as db:
        row = db.execute("SELECT * FROM mg_arcade_games WHERE game_id=?", (gid,)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["data"] = json.loads(item["data"])
    return item


def _score(uid, name, points, round_done=False):
    with _db() as db:
        db.execute("""INSERT INTO mg_arcade_scores(user_id,user_name,points,rounds,updated)
        VALUES(?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET
        user_name=excluded.user_name,points=mg_arcade_scores.points+excluded.points,
        rounds=mg_arcade_scores.rounds+excluded.rounds,updated=excluded.updated""",
        (str(uid), name[:80], int(points), 1 if round_done else 0, time.time()))


def _send(bot, chat, body, rows=None):
    args = {"parse_mode": "HTML"}
    if rows:
        args["reply_markup"] = {"inline_keyboard": rows}
    return bot.send_message(chat, body, **args)


def _btn(label, data):
    return {"text": label, "callback_data": data}


def menu():
    return ("🎮 <b>MASIH ARCADE | بازی‌های امتیازی</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "چهار بازی سریع با دکمه‌های واقعی داخل گروه؛ امتیازها مجازی‌اند و فقط برای جدول سرگرمی ثبت می‌شوند.\n"
            "هیچ پول، شرط مالی یا برداشت جایزه‌ای وجود ندارد.")


def keyboard():
    return [
        [_btn("💣 میدان بمب", "arc:start:bomb"), _btn("🚀 ضریب‌ساز", "arc:start:climb")],
        [_btn("🎡 گردونه امتیاز", "arc:start:wheel"), _btn("🃏 انتخاب کارت", "arc:start:cards")],
        [_btn("🏆 جدول امتیازها", "arc:top")],
    ]


def _start(bot, chat, actor, kind):
    uid = str(actor.get("id", ""))
    name = str(actor.get("first_name") or actor.get("username") or ("بازیکن " + uid[-4:]))
    gid = uuid.uuid4().hex[:10]
    if kind == "bomb":
        data = {"bomb": random.randrange(9), "opened": [], "points": 0}
        title = "💣 <b>میدان بمب</b>\n۹ خانه پیش روی توست؛ ۸ خانه امن و یک خانه بمب دارد. هر خانه امن ۵ امتیاز می‌دهد. اگر بمب را انتخاب کنی فقط همین دور تمام می‌شود؛ امتیازهای قبلی‌ات محفوظ‌اند."
        rows = [[_btn("❔", f"arc:pick:{gid}:{i}") for i in range(r * 3, r * 3 + 3)] for r in range(3)]
    elif kind == "climb":
        data = {"step": 0, "points": 0, "steps": [3, 6, 10, 15, 22]}
        title = "🚀 <b>ضریب‌ساز</b>\nهر مرحله امتیاز مجازی همان دور را بیشتر می‌کند. می‌توانی امتیاز همین دور را ثبت کنی یا ادامه بدهی؛ اگر مرحله شکست بخورد، فقط امتیاز همین دور صفر می‌شود، نه امتیاز قبلی حسابت."
        rows = [[_btn("🚀 ادامه مرحله", f"arc:climb:{gid}"), _btn("📥 ثبت امتیاز دور", f"arc:bank:{gid}")]]
    elif kind == "wheel":
        data = {"spun": False}
        title = "🎡 <b>گردونه امتیاز</b>\nیک بار بچرخان و امتیاز سرگرمی این دور را بگیر."
        rows = [[_btn("🎡 چرخاندن گردونه", f"arc:spin:{gid}")]]
    else:
        data = {"chosen": False}
        title = "🃏 <b>انتخاب کارت</b>\nیکی از سه کارت را انتخاب کن؛ هر کارت امتیاز مجازی متفاوتی دارد."
        rows = [[_btn("🂠 کارت اول", f"arc:card:{gid}:0"), _btn("🂠 کارت دوم", f"arc:card:{gid}:1"), _btn("🂠 کارت سوم", f"arc:card:{gid}:2")]]
    _save(gid, chat, uid, name, kind, "active", data)
    _send(bot, chat, f"{title}\n\n👤 بازیکن: <b>{html.escape(name)}</b>\nشناسه دور: <code>{gid}</code>", rows)


def handle_message(bot, message):
    chat = message.get("chat") or {}
    if chat.get("type") not in ("group", "supergroup"):
        return False
    text = (message.get("text") or "").strip().casefold()
    if text not in {"/arcade", "/arcade@masihgardbot", "بازی امتیازی", "بازی‌های امتیازی", "بازی های امتیازی", "آرکید"}:
        return False
    from moderation_service import ensure_group_trial
    if not ensure_group_trial(bot, message):
        return True
    _send(bot, chat.get("id"), menu(), keyboard())
    return True


def _finish(bot, game, points, message, announce=True):
    data = game["data"]
    if game["status"] != "active":
        return
    _score(game["user_id"], game["user_name"], points, True)
    data["final_points"] = int(points)
    _save(game["game_id"], game["chat_id"], game["user_id"], game["user_name"],
          game["kind"], "finished", data)
    if announce:
        _send(bot, game["chat_id"],
              f"{message}\n👤 {html.escape(game['user_name'])}\n"
              f"⭐ امتیاز این دور: <b>{int(points)}</b>\n"
              "امتیازهای قبلی محفوظ‌اند. برای دور بعد /arcade را بزن.")


def handle_callback(bot, callback):
    raw = str(callback.get("data") or "")
    if not raw.startswith("arc:"):
        return False
    actor = callback.get("from") or callback.get("from_user") or {}
    uid = str(actor.get("id", ""))
    parts = raw.split(":")
    try:
        bot.answer_callback(callback.get("id"), "در حال بررسی…")
    except Exception:
        pass
    action = parts[1] if len(parts) > 1 else ""
    if action == "top":
        with _db() as db:
            rows = db.execute("SELECT user_name,points,rounds FROM mg_arcade_scores ORDER BY points DESC,updated ASC LIMIT 10").fetchall()
        lines = ["🏆 <b>جدول امتیاز MASIH ARCADE</b>", "━━━━━━━━━━━━━━━━━━"]
        lines += [f"{i}. {html.escape(row['user_name'])} — <b>{row['points']}</b> امتیاز | {row['rounds']} دور" for i, row in enumerate(rows, 1)]
        if not rows:
            lines.append("هنوز امتیازی ثبت نشده است؛ اولین بازی را شروع کن.")
        _send(bot, (callback.get("message") or {}).get("chat", {}).get("id"), "\n".join(lines))
        return True
    if action == "start":
        chat = (callback.get("message") or {}).get("chat") or {}
        if chat.get("type") not in ("group", "supergroup"):
            _send(bot, chat.get("id"), "این بازی‌ها را از داخل گروه اجرا کن.")
            return True
        kind = parts[2] if len(parts) > 2 else ""
        if kind not in {"bomb", "climb", "wheel", "cards"}:
            return True
        _start(bot, chat.get("id"), actor, kind)
        return True
    gid = parts[2] if len(parts) > 2 else ""
    game = _get(gid)
    if not game or game["status"] != "active":
        return True
    if uid != game["user_id"]:
        try:
            bot.answer_callback(callback.get("id"), "این دور برای بازیکن دیگری است.", show_alert=True)
        except Exception:
            pass
        return True
    data = game["data"]
    chat_id = game["chat_id"]
    if action == "pick" and game["kind"] == "bomb":
        index = int(parts[3])
        if index < 0 or index > 8 or index in data["opened"]:
            return True
        if index == data["bomb"]:
            _finish(bot, game, data["points"], "💥 خانه بمب بود؛ دور تمام شد.")
            return True
        data["opened"].append(index)
        data["points"] += 5
        if len(data["opened"]) == 8:
            _finish(bot, game, data["points"] + 15, "🎉 همه خانه‌های امن پیدا شدند؛ ۱۵ امتیاز جایزه تکمیل!")
            return True
        _save(gid, chat_id, uid, game["user_name"], "bomb", "active", data)
        rows = [[_btn("✅" if i in data["opened"] else "❔",
                      f"arc:pick:{gid}:{i}") for i in range(r * 3, r * 3 + 3)] for r in range(3)]
        _send(bot, chat_id, f"✅ خانه امن بود! +۵ امتیاز\n⭐ امتیاز این دور: <b>{data['points']}</b>", rows)
        return True
    if action == "climb" and game["kind"] == "climb":
        if data["step"] >= len(data["steps"]):
            return True
        if random.random() < 0.22:
            _finish(bot, game, 0, "⚡ این مرحله به پایان نرسید؛ امتیاز همین دور صفر شد.")
            return True
        data["step"] += 1
        data["points"] = data["steps"][data["step"] - 1]
        if data["step"] == len(data["steps"]):
            _finish(bot, game, data["points"], "🏁 به آخرین مرحله رسیدی!")
            return True
        _save(gid, chat_id, uid, game["user_name"], "climb", "active", data)
        rows = [[_btn("🚀 ادامه بده", f"arc:climb:{gid}"), _btn("📥 ثبت امتیاز", f"arc:bank:{gid}")]]
        _send(bot, chat_id, f"✨ مرحله {data['step']} موفق!\nامتیاز قابل ثبت این دور: <b>{data['points']}</b>", rows)
        return True
    if action == "bank" and game["kind"] == "climb":
        _finish(bot, game, data["points"], "📥 امتیاز همین دور ثبت شد.")
        return True
    if action == "spin" and game["kind"] == "wheel":
        if data["spun"]:
            return True
        data["spun"] = True
        points = random.choice([0, 3, 5, 8, 12, 20])
        _finish(bot, game, points, f"🎡 گردونه ایستاد؛ {points} امتیاز مجازی گرفتی.")
        return True
    if action == "card" and game["kind"] == "cards":
        if data["chosen"]:
            return True
        index = int(parts[3])
        if index not in (0, 1, 2):
            return True
        data["chosen"] = True
        points = random.choice([0, 5, 10, 15])
        _finish(bot, game, points, f"🃏 کارت شماره {index + 1} باز شد؛ {points} امتیاز مجازی.")
        return True
    return True
