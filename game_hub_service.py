"""Persistent cross-game profiles, ratings and match history for MASIH GUARD."""
import json
import sqlite3
import time
from contextlib import contextmanager
from config import DB_PATH

GAME_LABELS = {
    "chess": "شطرنج",
    "battleship": "نبرد دریایی",
    "ludo": "لودو",
    "snakes": "مار و پله",
    "hokm": "حکم",
    "mafia": "مافیا",
    "panto": "پانتومیم",
    "family": "اسم‌وفامیل",
    "draw": "نقاشی گروهی",
    "mines": "میدان مین",
    "bang": "BANG",
}

@contextmanager
def _db():
    con = sqlite3.connect(str(DB_PATH), timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_game_matches(
            match_id TEXT PRIMARY KEY, game TEXT NOT NULL, chat_id TEXT NOT NULL,
            players_json TEXT NOT NULL, winners_json TEXT NOT NULL,
            is_draw INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_game_player_stats(
            user_id TEXT PRIMARY KEY, display_name TEXT NOT NULL,
            rating INTEGER NOT NULL DEFAULT 1000, played INTEGER NOT NULL DEFAULT 0,
            wins INTEGER NOT NULL DEFAULT 0, draws INTEGER NOT NULL DEFAULT 0,
            losses INTEGER NOT NULL DEFAULT 0, points INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL)""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_mg_game_stats_rating ON mg_game_player_stats(rating DESC, wins DESC)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_mg_game_matches_game ON mg_game_matches(game,created_at DESC)")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_mines_records(user_id TEXT PRIMARY KEY, wins INTEGER NOT NULL DEFAULT 0, best_seconds REAL)""")
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

def init_game_hub():
    with _db():
        pass

def record_match(match_id, game, chat_id, players, winner_ids=None, draw=False):
    """Idempotently record a completed game. players: [{id,name}, ...]."""
    normalized = []
    seen = set()
    for player in players or []:
        uid = str(player.get("id", ""))
        if not uid or uid in seen:
            continue
        seen.add(uid)
        normalized.append({"id": uid, "name": str(player.get("name") or "بازیکن")[:48]})
    if len(normalized) < 2:
        return False
    winners = {str(x) for x in (winner_ids or [])}
    if not draw and not winners:
        return False
    if not draw and not winners.issubset(seen):
        return False
    game = game if game in GAME_LABELS else "other"
    with _db() as con:
        cur = con.execute(
            "INSERT OR IGNORE INTO mg_game_matches(match_id,game,chat_id,players_json,winners_json,is_draw,created_at) VALUES(?,?,?,?,?,?,?)",
            (str(match_id), game, str(chat_id), json.dumps(normalized, ensure_ascii=False),
             json.dumps(sorted(winners)), int(bool(draw)), time.time()))
        if cur.rowcount == 0:
            return False
        for p in normalized:
            won = p["id"] in winners
            if draw:
                rating_delta, points, field = 0, 1, "draws"
            elif won:
                rating_delta, points, field = (12 if len(normalized) > 2 else 16), 3, "wins"
            else:
                rating_delta, points, field = (-8 if len(normalized) > 2 else -16), 0, "losses"
            con.execute("""INSERT INTO mg_game_player_stats
                (user_id,display_name,rating,played,wins,draws,losses,points,updated_at)
                VALUES(?,?,?,1,?,?,?, ?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                display_name=excluded.display_name,
                rating=MAX(100,mg_game_player_stats.rating+?),
                played=mg_game_player_stats.played+1,
                wins=mg_game_player_stats.wins+excluded.wins,
                draws=mg_game_player_stats.draws+excluded.draws,
                losses=mg_game_player_stats.losses+excluded.losses,
                points=mg_game_player_stats.points+excluded.points,
                updated_at=excluded.updated_at""",
                (p["id"], p["name"], 1000 + rating_delta, int(field == "wins"),
                 int(field == "draws"), int(field == "losses"), points, time.time(), rating_delta))
    return True

def leaderboard_text(limit=10, game=None):
    if game == "mines":
        with _db() as con:
            rows = con.execute("SELECT user_id,wins,best_seconds FROM mg_mines_records ORDER BY wins DESC,best_seconds ASC LIMIT ?",
                               (max(1, min(int(limit), 20)),)).fetchall()
        if not rows:
            return "💣 هنوز رکوردی در میدان مین ثبت نشده است."
        lines = ["💣 <b>رتبه‌بندی میدان مین</b>", "━━━━━━━━━━━━━━━━━━"]
        for i, row in enumerate(rows, 1):
            best = "—" if row["best_seconds"] is None else f"{int(row['best_seconds'])} ثانیه"
            lines.append(f"{i}. بازیکن <code>{_esc(row['user_id'])}</code> — برد {row['wins']} | بهترین زمان {best}")
        return "\n".join(lines)
    if game:
        if game not in GAME_LABELS:
            return "🎮 نام بازی شناخته نشد."
        with _db() as con:
            matches = con.execute(
                "SELECT players_json,winners_json,is_draw FROM mg_game_matches WHERE game=? ORDER BY created_at DESC",
                (game,)).fetchall()
        scores = {}
        for match in matches:
            players = json.loads(match["players_json"])
            winners = set(json.loads(match["winners_json"]))
            for player in players:
                uid = str(player["id"])
                item = scores.setdefault(uid, {"name": player["name"], "played": 0, "wins": 0, "draws": 0, "losses": 0, "points": 0})
                item["played"] += 1
                if match["is_draw"]:
                    item["draws"] += 1
                    item["points"] += 1
                elif uid in winners:
                    item["wins"] += 1
                    item["points"] += 3
                else:
                    item["losses"] += 1
        ordered = sorted(scores.values(), key=lambda x: (x["points"], x["wins"], -x["losses"]), reverse=True)[:max(1, min(int(limit), 20))]
        if not ordered:
            return f"🏆 هنوز نتیجه‌ای برای {GAME_LABELS[game]} ثبت نشده است."
        lines = [f"🏆 <b>رتبه‌بندی {GAME_LABELS[game]}</b>", "━━━━━━━━━━━━━━━━━━"]
        for i, row in enumerate(ordered, 1):
            lines.append(f"{i}. <b>{_esc(row['name'])}</b> — {row['points']} امتیاز | برد {row['wins']} | بازی {row['played']}")
        return "\n".join(lines)
    with _db() as con:
        rows = con.execute("""SELECT display_name,rating,played,wins,points
            FROM mg_game_player_stats ORDER BY rating DESC,wins DESC,points DESC,played ASC LIMIT ?""",
            (max(1, min(int(limit), 20)),)).fetchall()
    if not rows:
        return "🏆 هنوز نتیجه‌ای در رتبه‌بندی بازی‌ها ثبت نشده است."
    lines = ["🏆 <b>رتبه‌بندی کلی بازیکنان</b>", "━━━━━━━━━━━━━━━━━━"]
    for i, row in enumerate(rows, 1):
        lines.append(f"{i}. <b>{_esc(row['display_name'])}</b> — امتیاز رتبه {row['rating']} | برد {row['wins']} | بازی {row['played']}")
    lines.append("\nامتیاز رتبه از ۱۰۰۰ آغاز می‌شود؛ نتایج هر مسابقه فقط یک‌بار ثبت می‌شوند.")
    return "\n".join(lines)

def _esc(value):
    import html
    return html.escape(str(value))

def profile_text(user_id):
    with _db() as con:
        row = con.execute("SELECT * FROM mg_game_player_stats WHERE user_id=?", (str(user_id),)).fetchone()
        recent = con.execute("""SELECT game,is_draw,winners_json,players_json,created_at
            FROM mg_game_matches WHERE players_json LIKE ? ORDER BY created_at DESC LIMIT 5""",
            ('%"id": "' + str(user_id) + '"%',)).fetchall()
    with _db() as con:
        mines = con.execute("SELECT wins,best_seconds FROM mg_mines_records WHERE user_id=?", (str(user_id),)).fetchone()
    if not row and not mines:
        return "🎮 هنوز سابقه مسابقه‌ای برای شما ثبت نشده است."
    if not row:
        best = "—" if mines["best_seconds"] is None else f"{int(mines['best_seconds'])} ثانیه"
        return f"💣 <b>رکورد میدان مین</b>\nبردهای موفق: {mines['wins']}\nبهترین زمان: {best}"
    lines = [f"🎮 <b>پروفایل بازی { _esc(row['display_name']) }</b>",
             f"⭐ رتبه: <b>{row['rating']}</b> | امتیاز: <b>{row['points']}</b>",
             f"🎯 مسابقه: {row['played']} | 🏆 برد: {row['wins']} | 🤝 مساوی: {row['draws']} | باخت: {row['losses']}"]
    if mines:
        best = "—" if mines["best_seconds"] is None else f"{int(mines['best_seconds'])} ثانیه"
        lines.append(f"💣 میدان مین: {mines['wins']} برد | بهترین زمان {best}")
    if recent:
        lines += ["", "🕘 <b>پنج نتیجه اخیر</b>"]
        for item in recent:
            players = json.loads(item["players_json"])
            names = "، ".join(_esc(p["name"]) for p in players)
            result = "مساوی" if item["is_draw"] else ("برد" if str(user_id) in json.loads(item["winners_json"]) else "باخت")
            lines.append(f"• {GAME_LABELS.get(item['game'], item['game'])}: {result} ({names})")
    return "\n".join(lines)

def handle_message(bot, message):
    text = (message.get("text") or "").strip()
    actor = message.get("from") or message.get("from_user") or {}
    uid = str(actor.get("id", ""))
    if not uid:
        return False
    lowered = text.casefold()
    if lowered in {"رتبه بازی", "رتبه‌بندی بازی", "لیدربورد بازی", "قهرمانان بازی"}:
        bot.send_message((message.get("chat") or {}).get("id"), leaderboard_text(), parse_mode="HTML")
        return True
    if lowered.startswith("رتبه بازی "):
        requested = lowered[len("رتبه بازی "):].strip()
        aliases = {"شطرنج":"chess", "نبرد دریایی":"battleship", "لودو":"ludo", "مار و پله":"snakes", "حکم":"hokm", "مافیا":"mafia", "پانتومیم":"panto", "اسم و فامیل":"family", "اسم‌وفامیل":"family", "نقاشی":"draw", "میدان مین":"mines", "مین":"mines", "بنگ":"bang"}
        key = aliases.get(requested)
        if not key:
            bot.send_message((message.get("chat") or {}).get("id"), "نام بازی را از فهرست بازی‌های ربات انتخاب کن.")
        else:
            bot.send_message((message.get("chat") or {}).get("id"), leaderboard_text(game=key), parse_mode="HTML")
        return True
    if lowered in {"آمار بازی", "پروفایل بازی", "سابقه بازی", "تاریخچه بازی"}:
        bot.send_message((message.get("chat") or {}).get("id"), profile_text(uid), parse_mode="HTML")
        return True
    return False
