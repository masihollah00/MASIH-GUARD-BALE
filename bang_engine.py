"""BANG strategy arena for MASIH GUARD.

A fictional, turn-based energy game. All actions are abstract game mechanics;
there are no real-world weapon instructions or real-money stakes.
"""
import calendar
import html
import json
import logging
import random
import sqlite3
import time
import uuid
from config import DB_PATH, OWNER_ID, OWNER_USERNAME

log = logging.getLogger("masih-bang")
MIN_PLAYERS = 3
MAX_PLAYERS = 6
MAX_ENERGY = 5
MAX_SHIELD = 60
TURN_ACTIONS = ("pulse", "shield", "charge")


def _db():
    con = sqlite3.connect(str(DB_PATH), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init_bang_db():
    with _db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_rooms(
            room_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, host_id TEXT NOT NULL,
            state TEXT NOT NULL, data_json TEXT NOT NULL,
            created_at REAL NOT NULL, updated_at REAL NOT NULL)""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_bang_chat_state ON mg_bang_rooms(chat_id,state)")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_profiles(
            user_id TEXT PRIMARY KEY, display_name TEXT NOT NULL,
            played INTEGER NOT NULL DEFAULT 0, wins INTEGER NOT NULL DEFAULT 0,
            losses INTEGER NOT NULL DEFAULT 0, xp INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_results(
            room_id TEXT PRIMARY KEY, winner_id TEXT NOT NULL DEFAULT '',
            finished_at REAL NOT NULL, payload_json TEXT NOT NULL DEFAULT '{}')""")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_events(
            event_id INTEGER PRIMARY KEY AUTOINCREMENT, room_id TEXT NOT NULL,
            actor_id TEXT NOT NULL DEFAULT '', event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL)""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_bang_events_room ON mg_bang_events(room_id,event_id)")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_daily(
            user_id TEXT NOT NULL, mission_date TEXT NOT NULL,
            matches INTEGER NOT NULL DEFAULT 0, wins INTEGER NOT NULL DEFAULT 0,
            shields INTEGER NOT NULL DEFAULT 0, charges INTEGER NOT NULL DEFAULT 0,
            pulses INTEGER NOT NULL DEFAULT 0, claimed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id,mission_date))""")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_achievements(
            user_id TEXT NOT NULL, achievement_key TEXT NOT NULL,
            unlocked_at REAL NOT NULL, PRIMARY KEY(user_id,achievement_key))""")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_clans(
            clan_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE,
            owner_id TEXT NOT NULL, created_at REAL NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_clan_members(
            user_id TEXT PRIMARY KEY, clan_id INTEGER NOT NULL,
            joined_at REAL NOT NULL,
            FOREIGN KEY(clan_id) REFERENCES mg_bang_clans(clan_id) ON DELETE CASCADE)""")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_tournaments(
            tournament_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, host_id TEXT NOT NULL,
            status TEXT NOT NULL, data_json TEXT NOT NULL,
            created_at REAL NOT NULL, updated_at REAL NOT NULL)""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_bang_tournaments_chat ON mg_bang_tournaments(chat_id,status)")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_clan_seasons(
            clan_id INTEGER NOT NULL, season_type TEXT NOT NULL, season_key TEXT NOT NULL,
            clan_name TEXT NOT NULL, played INTEGER NOT NULL DEFAULT 0,
            wins INTEGER NOT NULL DEFAULT 0, points INTEGER NOT NULL DEFAULT 0,
            xp INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL,
            PRIMARY KEY(clan_id,season_type,season_key))""")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_clan_season_awards(
            season_type TEXT NOT NULL, season_key TEXT NOT NULL, clan_id INTEGER NOT NULL,
            award_key TEXT NOT NULL, awarded_at REAL NOT NULL,
            PRIMARY KEY(season_type,season_key))""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_bang_clan_seasons_rank ON mg_bang_clan_seasons(season_type,season_key,points DESC,wins DESC,xp DESC)")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_quick_players(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL, display_name TEXT NOT NULL,
            last_seen REAL NOT NULL, PRIMARY KEY(chat_id,user_id))""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_bang_quick_players_seen ON mg_bang_quick_players(chat_id,last_seen DESC)")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_quick_scores(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL, display_name TEXT NOT NULL,
            score INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL,
            PRIMARY KEY(chat_id,user_id))""")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_quick_cooldowns(
            user_id TEXT PRIMARY KEY, last_shot REAL NOT NULL, chat_id TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS mg_bang_quick_events(
            event_id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            shooter_id TEXT NOT NULL, mode TEXT NOT NULL, losers_json TEXT NOT NULL,
            winners_json TEXT NOT NULL, reason TEXT NOT NULL, created_at REAL NOT NULL)""")
        columns = {row["name"] for row in con.execute("PRAGMA table_info(mg_bang_quick_events)")}
        if "details_json" not in columns:
            con.execute("ALTER TABLE mg_bang_quick_events ADD COLUMN details_json TEXT NOT NULL DEFAULT '{}'")
        if "source_message_id" not in columns:
            con.execute("ALTER TABLE mg_bang_quick_events ADD COLUMN source_message_id TEXT")
        con.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_bang_quick_event_source
            ON mg_bang_quick_events(chat_id,source_message_id)
            WHERE source_message_id IS NOT NULL""")


def _save(room):
    now = time.time()
    with _db() as con:
        con.execute("""INSERT INTO mg_bang_rooms
            (room_id,chat_id,host_id,state,data_json,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(room_id) DO UPDATE SET state=excluded.state,
            data_json=excluded.data_json,updated_at=excluded.updated_at""",
            (room["room_id"], str(room["chat_id"]), str(room["host_id"]),
             room["state"], json.dumps(room["data"], ensure_ascii=False),
             room.get("created_at", now), now))


def _get(room_id):
    with _db() as con:
        row = con.execute("SELECT * FROM mg_bang_rooms WHERE room_id=?", (room_id,)).fetchone()
    if not row:
        return None
    room = dict(row)
    room["data"] = json.loads(room.pop("data_json"))
    return room


def _active(chat_id):
    with _db() as con:
        row = con.execute("""SELECT * FROM mg_bang_rooms WHERE chat_id=?
            AND state IN ('lobby','active') ORDER BY updated_at DESC LIMIT 1""",
            (str(chat_id),)).fetchone()
    if not row:
        return None
    room = dict(row)
    room["data"] = json.loads(room.pop("data_json"))
    return room


def _btn(label, payload):
    return {"text": label, "callback_data": payload}


def _send(bot, chat_id, text, rows=None):
    kwargs = {"parse_mode": "HTML"}
    if rows is not None:
        kwargs["reply_markup"] = {"inline_keyboard": rows}
    return bot.send_message(chat_id, text, **kwargs)


def _publish(bot, room):
    kwargs = {"parse_mode": "HTML", "reply_markup": {"inline_keyboard": _keyboard(room)}}
    message_id = room["data"].get("message_id")
    if message_id:
        try:
            bot.edit_message_text(room["chat_id"], message_id, _room_text(room), **kwargs)
            _save(room)
            return
        except Exception:
            log.info("BANG lobby edit unavailable; sending replacement message", exc_info=True)
    sent = _send(bot, room["chat_id"], _room_text(room), _keyboard(room))
    if isinstance(sent, dict) and sent.get("message_id") is not None:
        # Keep the API's native message_id type (normally integer) for editMessageText.
        room["data"]["message_id"] = sent["message_id"]
        _save(room)


def _answer(bot, callback, text):
    try:
        bot.answer_callback(callback.get("id") or callback.get("callback_query_id"), text)
    except Exception:
        log.debug("BANG callback acknowledgement failed", exc_info=True)


def _profile(user_id, name, played=0, wins=0, losses=0, xp=0):
    with _db() as con:
        con.execute("""INSERT INTO mg_bang_profiles(user_id,display_name,played,wins,losses,xp,updated_at)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET
            display_name=excluded.display_name,played=played+excluded.played,
            wins=wins+excluded.wins,losses=losses+excluded.losses,
            xp=xp+excluded.xp,updated_at=excluded.updated_at""",
            (str(user_id), str(name)[:48], played, wins, losses, xp, time.time()))



def _clan_season_keys(timestamp=None):
    stamp = time.time() if timestamp is None else float(timestamp)
    return {"weekly": time.strftime("%G-W%V", time.gmtime(stamp)),
            "monthly": time.strftime("%Y-%m", time.gmtime(stamp))}


def _record_clan_season(con, players, winner_id, now):
    ids = [str(p.get("id", "")) for p in players if str(p.get("id", ""))]
    if len(ids) < 2:
        return
    placeholders = ",".join("?" for _ in ids)
    rows = con.execute(
        f"""SELECT m.user_id,m.clan_id,c.name FROM mg_bang_clan_members m
            JOIN mg_bang_clans c ON c.clan_id=m.clan_id
            WHERE m.user_id IN ({placeholders})""", ids).fetchall()
    grouped = {}
    for row in rows:
        grouped.setdefault(int(row["clan_id"]), {"name": row["name"], "users": []})["users"].append(str(row["user_id"]))
    if len(grouped) < 2:
        return
    keys = _clan_season_keys(now)
    for clan_id, clan in grouped.items():
        won = str(winner_id or "") in clan["users"]
        points, bonus_xp = 1 + (3 if won else 0), 25 + (75 if won else 0)
        for season_type, season_key in keys.items():
            con.execute("""INSERT INTO mg_bang_clan_seasons
                (clan_id,season_type,season_key,clan_name,played,wins,points,xp,updated_at)
                VALUES(?,?,?,?,1,?,?,?,?)
                ON CONFLICT(clan_id,season_type,season_key) DO UPDATE SET
                clan_name=excluded.clan_name,played=played+1,wins=wins+excluded.wins,
                points=points+excluded.points,xp=xp+excluded.xp,updated_at=excluded.updated_at""",
                (clan_id, season_type, season_key, clan["name"], int(won), points, bonus_xp, now))
        for user_id in clan["users"]:
            con.execute("UPDATE mg_bang_profiles SET xp=xp+?,updated_at=? WHERE user_id=?",
                        (bonus_xp, now, user_id))
            con.execute("INSERT OR IGNORE INTO mg_bang_achievements(user_id,achievement_key,unlocked_at) VALUES(?,?,?)",
                        (user_id, "clan_match", now))
            if won:
                con.execute("INSERT OR IGNORE INTO mg_bang_achievements(user_id,achievement_key,unlocked_at) VALUES(?,?,?)",
                            (user_id, "clan_win", now))


def _finalize_clan_seasons():
    current = _clan_season_keys()
    with _db() as con:
        for season_type, current_key in current.items():
            old = con.execute("SELECT DISTINCT season_key FROM mg_bang_clan_seasons WHERE season_type=? AND season_key<>?",
                              (season_type, current_key)).fetchall()
            for item in old:
                season_key = item["season_key"]
                exists = con.execute("SELECT 1 FROM mg_bang_clan_season_awards WHERE season_type=? AND season_key=?",
                                     (season_type, season_key)).fetchone()
                if exists:
                    continue
                champion = con.execute("""SELECT clan_id FROM mg_bang_clan_seasons
                    WHERE season_type=? AND season_key=?
                    ORDER BY points DESC,wins DESC,xp DESC,clan_id ASC LIMIT 1""",
                    (season_type, season_key)).fetchone()
                if not champion:
                    continue
                clan_id = int(champion["clan_id"])
                badge_key = f"clan_champion_{season_type}_{season_key}"
                members = con.execute("SELECT user_id FROM mg_bang_clan_members WHERE clan_id=?",
                                       (clan_id,)).fetchall()
                for member in members:
                    con.execute("INSERT OR IGNORE INTO mg_bang_achievements(user_id,achievement_key,unlocked_at) VALUES(?,?,?)",
                                (str(member["user_id"]), badge_key, time.time()))
                con.execute("""INSERT OR IGNORE INTO mg_bang_clan_season_awards
                    (season_type,season_key,clan_id,award_key,awarded_at) VALUES(?,?,?,?,?)""",
                    (season_type, season_key, clan_id, badge_key, time.time()))


def _clan_season_leaderboard_text():
    _finalize_clan_seasons()
    keys = _clan_season_keys()
    lines = ["🏆 <b>لیگ تیمی سراسری BANG</b>", "━━━━━━━━━━━━━━━━━━━━",
             "امتیاز کلن‌ها از مسابقات بین‌کلنی در تمام گروه‌ها جمع می‌شود."]
    labels = {"weekly": "فصل هفتگی", "monthly": "فصل ماهانه"}
    with _db() as con:
        for season_type in ("weekly", "monthly"):
            season_key = keys[season_type]
            rows = con.execute("""SELECT clan_name,played,wins,points,xp FROM mg_bang_clan_seasons
                WHERE season_type=? AND season_key=?
                ORDER BY points DESC,wins DESC,xp DESC,clan_id ASC LIMIT 10""",
                (season_type, season_key)).fetchall()
            lines.extend(["", f"📅 <b>{labels[season_type]} | {season_key}</b>"])
            if not rows:
                lines.append("هنوز نتیجه بین‌کلنی برای این فصل ثبت نشده است.")
            for index, row in enumerate(rows, 1):
                medal = "🥇" if index == 1 else "🥈" if index == 2 else "🥉" if index == 3 else f"{index}."
                lines.append(f"{medal} <b>{html.escape(row['clan_name'])}</b> — {row['points']} امتیاز | {row['wins']} برد | {row['played']} مسابقه | {row['xp']} XP تیمی")
    lines += ["", "🎖️ قهرمان هر فصل پس از پایان فصل نشان افتخار می‌گیرد.",
              "🎁 پاداش هر مسابقه بین‌کلنی: ۲۵ XP حضور و ۷۵ XP اضافه برای اعضای کلن برنده."]
    return "\n".join(lines)


def _tournament_history_text(chat_id):
    with _db() as con:
        rows = con.execute("""SELECT tournament_id,status,data_json FROM mg_bang_tournaments
            WHERE chat_id=? ORDER BY updated_at DESC LIMIT 8""", (str(chat_id),)).fetchall()
    lines = ["📚 <b>تاریخچه تورنمنت‌های BANG</b>", "━━━━━━━━━━━━━━━━━━━━"]
    if not rows:
        lines.append("هنوز تورنمنتی در این گروه ثبت نشده است.")
    for row in rows:
        try:
            data = json.loads(row["data_json"])
        except (TypeError, ValueError):
            data = {}
        champion = data.get("champion") or {}
        status = {"registration": "ثبت‌نام", "running": "درحال‌برگزاری",
                  "finished": "پایان‌یافته", "cancelled": "لغوشده"}.get(row["status"], row["status"])
        suffix = f" | قهرمان: {html.escape(str(champion.get('name', '—')))}" if champion else ""
        lines.append(f"• <code>{html.escape(row['tournament_id'])}</code> — {status}{suffix}")
    return "\n".join(lines)


def _finish(room, winner_id=None):
    """Finish a room exactly once, even if a callback is delivered twice."""
    winner = str(winner_id) if winner_id is not None else ""
    now = time.time()
    with _db() as con:
        cur = con.execute(
            "INSERT OR IGNORE INTO mg_bang_results(room_id,winner_id,finished_at,payload_json) VALUES(?,?,?,?)",
            (str(room["room_id"]), winner, now,
             json.dumps({"players": room["data"].get("players", [])}, ensure_ascii=False)),
        )
        if cur.rowcount != 1:
            room["state"] = "finished"
            room["data"]["winner_id"] = winner
            return False
        for p in room["data"].get("players", []):
            won = str(p.get("id")) == winner
            con.execute("INSERT OR IGNORE INTO mg_bang_daily(user_id,mission_date) VALUES(?,?)",
                        (str(p["id"]), _mission_date()))
            con.execute("UPDATE mg_bang_daily SET matches=matches+1,wins=wins+? WHERE user_id=? AND mission_date=?",
                        (int(won), str(p["id"]), _mission_date()))
            con.execute("INSERT OR IGNORE INTO mg_bang_achievements(user_id,achievement_key,unlocked_at) VALUES(?,?,?)",
                        (str(p["id"]), "first_match", now))
            if won:
                con.execute("INSERT OR IGNORE INTO mg_bang_achievements(user_id,achievement_key,unlocked_at) VALUES(?,?,?)",
                            (str(p["id"]), "first_win", now))
            con.execute(
                """INSERT INTO mg_bang_profiles(user_id,display_name,played,wins,losses,xp,updated_at)
                   VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET
                   display_name=excluded.display_name, played=played+1,
                   wins=wins+excluded.wins, losses=losses+excluded.losses,
                   xp=xp+excluded.xp, updated_at=excluded.updated_at""",
                (str(p["id"]), str(p.get("name", "بازیکن"))[:48], 1,
                 int(won), int(not won), 100 if won else 25, now),
            )
        _record_clan_season(con, room["data"].get("players", []), winner, now)
    room["state"] = "finished"
    room["data"]["winner_id"] = winner
    _save(room)
    try:
        from game_hub_service import record_match
        players = [{"id": str(p["id"]), "name": str(p.get("name", "بازیکن"))}
                   for p in room["data"].get("players", [])]
        record_match(
            f"bang:{room['room_id']}", "bang", room["chat_id"], players,
            winner_ids=[winner] if winner else [], draw=not bool(winner),
        )
    except Exception:
        log.exception("Could not sync BANG result to cross-game hub")
    try:
        _tournament_match_finished(room, winner)
    except Exception:
        log.exception("Could not advance BANG tournament after match")
    return True


def _living(room):
    return [p for p in room["data"]["players"] if p["hp"] > 0]


def _turn_player(room):
    players = _living(room)
    if not players:
        return None
    idx = int(room["data"].get("turn", 0)) % len(players)
    return players[idx]


def _room_text(room):
    d = room["data"]
    players = d["players"]
    state_label = "🟡 لابی و انتظار" if room["state"] == "lobby" else "🟢 میدان در جریان" if room["state"] == "active" else "🏁 مسابقه پایان‌یافته"
    lines = ["╭━━━ 💠 <b>MASIH BANG ARENA</b> ━━━╮",
             f"🎮 وضعیت: <b>{state_label}</b>",
             f"👥 ترکیب میدان: <b>{len(players)}/{MAX_PLAYERS}</b>",
             "━━━━━━━━━━━━━━━━━━━━"]
    for i, p in enumerate(players, 1):
        if p["hp"] <= 0:
            status = "⛔ از دور خارج"
        else:
            status = f"💚 سلامت {p['hp']}  |  🛡 سپر {p['shield']}  |  ⚡ انرژی {p['energy']}"
        lines.append(f"{i}. <b>{html.escape(p['name'])}</b>\n   {status}")
    if room["state"] == "active":
        current = _turn_player(room)
        if current:
            lines += ["━━━━━━━━━━━━━━━━━━━━",
                      f"⚡ نوبت: <b>{html.escape(current['name'])}</b>",
                      f"🔁 دور: <b>{d.get('round', 1)}</b>",
                      "حرکت‌ها فقط با دکمه‌های همین اتاق انجام می‌شوند."]
    elif room["state"] == "finished":
        winner = d.get("winner_id")
        name = next((p["name"] for p in players if str(p["id"]) == str(winner)), "")
        lines += ["━━━━━━━━━━━━━━━━━━━━", f"🏆 برنده: <b>{html.escape(name) if name else 'بدون برنده'}</b>"]
    else:
        lines += ["━━━━━━━━━━━━━━━━━━━━", "برای پیوستن، دکمه ورود را بزنید. میزبان پس از حضور حداقل دو نفر بازی را آغاز می‌کند."]
    lines += ["", "<i>تمام تجهیزات و امتیازها مجازی‌اند؛ هیچ پول یا جایزه مالی در بازی وجود ندارد.</i>"]
    return "\n".join(lines)


def _keyboard(room):
    rid = room["room_id"]
    d = room["data"]
    if room["state"] == "lobby":
        rows = [[_btn("➕ ورود به مسابقه", f"bang:join:{rid}"),
                 _btn("🚪 خروج", f"bang:leave:{rid}")],
                [_btn("▶️ شروع مسابقه", f"bang:start:{rid}"),
                 _btn("🔄 تازه‌سازی", f"bang:refresh:{rid}")]]
        return rows
    if room["state"] == "active":
        current = _turn_player(room)
        if not current:
            return []
        rows = [[_btn("🛡️ فعال‌سازی سپر", f"bang:act:{rid}:shield"),
                 _btn("⚡ شارژ انرژی", f"bang:act:{rid}:charge")],
                [_btn("💚 بازیابی سلامت", f"bang:act:{rid}:repair")]]
        targets = [p for p in _living(room) if str(p["id"]) != str(current["id"])]
        for p in targets:
            rows.append([
                _btn("💥 پَخ پالس: " + p["name"][:14], f"bang:target:{rid}:{p['id']}"),
                _btn("🌟 موج انرژی: " + p["name"][:14], f"bang:target:{rid}:{p['id']}:overload")
            ])
        return rows
    return [[_btn("🏆 آمار بازیکنان", "bang:leaderboard"), _btn("🔁 بازی دوباره", f"bang:rematch:{rid}")]]


def create_room(bot, message):
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    chat_id = chat.get("id")
    uid = str(sender.get("id", ""))
    if chat.get("type") not in ("group", "supergroup"):
        _send(bot, chat_id, "💠 بازی BANG را از داخل گروه ایجاد کن.")
        return True
    existing = _active(chat_id)
    if existing:
        _send(bot, chat_id, "⚠️ در این گروه یک اتاق BANG فعال است. ابتدا همان مسابقه را تمام کنید.")
        return True
    from moderation_service import ensure_group_trial
    if not ensure_group_trial(bot, message):
        return True
    name = sender.get("first_name") or sender.get("username") or "بازیکن"
    rid = uuid.uuid4().hex[:8]
    room = {"room_id": rid, "chat_id": str(chat_id), "host_id": uid,
            "state": "lobby", "created_at": time.time(),
            "data": {"players": [{"id": uid, "name": name[:48], "hp": 100,
                                  "shield": 0, "energy": 3, "wins": 0}],
                     "turn": 0, "round": 1, "last_target": "", "history": []}}
    _save(room)
    _publish(bot, room)
    return True


def _mission_date():
    return time.strftime("%Y-%m-%d", time.gmtime())


def _record_daily_action(user_id, action):
    column = {"shield": "shields", "charge": "charges", "pulse": "pulses"}.get(action)
    if not column:
        return
    with _db() as con:
        con.execute("INSERT OR IGNORE INTO mg_bang_daily(user_id,mission_date) VALUES(?,?)",
                    (str(user_id), _mission_date()))
        con.execute(f"UPDATE mg_bang_daily SET {column}={column}+1 WHERE user_id=? AND mission_date=?",
                    (str(user_id), _mission_date()))
        total = con.execute(f"SELECT {column} FROM mg_bang_daily WHERE user_id=? AND mission_date=?",
                            (str(user_id), _mission_date())).fetchone()[0]
        if total >= 10:
            con.execute("INSERT OR IGNORE INTO mg_bang_achievements(user_id,achievement_key,unlocked_at) VALUES(?,?,?)",
                        (str(user_id), f"{action}_10", time.time()))


def _daily_text(user_id):
    with _db() as con:
        row = con.execute("SELECT * FROM mg_bang_daily WHERE user_id=? AND mission_date=?",
                          (str(user_id), _mission_date())).fetchone()
    values = dict(row) if row else {}
    tasks = [
        ("matches", "تکمیل یک مسابقه", 1),
        ("wins", "کسب یک پیروزی", 1),
        ("shields", "استفاده از سپر دو بار", 2),
        ("pulses", "اجرای پالس یک بار", 1),
    ]
    lines = ["📜 <b>ماموریت‌های روزانه BANG</b>", "━━━━━━━━━━━━━━━━━━━━"]
    completed = 0
    for key, label, target in tasks:
        current = min(target, int(values.get(key, 0)))
        if current >= target:
            completed += 1
        lines.append(f"{'✅' if current >= target else '▫️'} {label}: {current}/{target}")
    claimed = int(values.get("claimed", 0))
    lines += ["━━━━━━━━━━━━━━━━━━━━",
              "🎁 پاداش تکمیل همه مأموریت‌ها: ۳۰ XP",
              ("پاداش امروز دریافت شده است." if claimed else
               ("همه مأموریت‌ها تکمیل شده‌اند؛ با «دریافت پاداش بنگ» جایزه را بگیر." if completed == len(tasks) else "پس از تکمیل مأموریت‌ها، پاداش فعال می‌شود."))]
    return "\n".join(lines)


def _claim_daily(user_id):
    with _db() as con:
        con.execute("INSERT OR IGNORE INTO mg_bang_daily(user_id,mission_date) VALUES(?,?)",
                    (str(user_id), _mission_date()))
        row = con.execute("SELECT * FROM mg_bang_daily WHERE user_id=? AND mission_date=?",
                          (str(user_id), _mission_date())).fetchone()
        if not row or int(row["matches"]) < 1 or int(row["wins"]) < 1 or int(row["shields"]) < 2 or int(row["pulses"]) < 1:
            return False
        if int(row["claimed"]):
            return False
        claimed = con.execute(
            "UPDATE mg_bang_daily SET claimed=1 WHERE user_id=? AND mission_date=? AND claimed=0",
            (str(user_id), _mission_date()),
        )
        if claimed.rowcount != 1:
            return False
        con.execute("""INSERT INTO mg_bang_profiles(user_id,display_name,played,wins,losses,xp,updated_at)
                       VALUES(?, 'بازیکن',0,0,0,30,?)
                       ON CONFLICT(user_id) DO UPDATE SET xp=xp+30,updated_at=excluded.updated_at""",
                    (str(user_id), time.time()))
        return True


def _achievement_text(user_id):
    labels = {
        "first_match": "اولین مسابقه",
        "first_win": "اولین پیروزی",
        "shield_10": "استاد سپر",
        "charge_10": "مدیریت انرژی",
        "pulse_10": "فرمانروای پالس",
        "clan_match": "عضو لیگ تیمی",
        "clan_win": "پیروزی تیمی",
    }
    with _db() as con:
        rows = con.execute("SELECT achievement_key,unlocked_at FROM mg_bang_achievements WHERE user_id=? ORDER BY unlocked_at DESC",
                           (str(user_id),)).fetchall()
    for row in rows:
        key = str(row["achievement_key"])
        if key.startswith("clan_champion_weekly_"):
            labels[key] = "قهرمان فصل هفتگی " + key[len("clan_champion_weekly_"):]
        elif key.startswith("clan_champion_monthly_"):
            labels[key] = "قهرمان فصل ماهانه " + key[len("clan_champion_monthly_"):]
    lines = ["🏅 <b>دستاوردهای BANG</b>", "━━━━━━━━━━━━━━━━━━━━"]
    if not rows:
        lines.append("هنوز دستاوردی باز نشده است؛ اولین مسابقه‌ات را کامل کن.")
    else:
        lines.extend("🏆 " + html.escape(labels.get(r["achievement_key"], r["achievement_key"])) for r in rows)
    return "\n".join(lines)


def _clan_text(user_id):
    with _db() as con:
        row = con.execute("""SELECT c.clan_id,c.name,c.owner_id,COUNT(m.user_id) AS members
                             FROM mg_bang_clans c JOIN mg_bang_clan_members m ON m.clan_id=c.clan_id
                             WHERE c.clan_id=(SELECT clan_id FROM mg_bang_clan_members WHERE user_id=?)
                             GROUP BY c.clan_id""", (str(user_id),)).fetchone()
        top = con.execute("""SELECT c.clan_id,c.name,COUNT(m.user_id) AS members,
                                    COALESCE(SUM(p.wins),0) AS wins,
                                    COALESCE(SUM(p.xp),0) AS xp
                             FROM mg_bang_clans c
                             LEFT JOIN mg_bang_clan_members m ON m.clan_id=c.clan_id
                             LEFT JOIN mg_bang_profiles p ON p.user_id=m.user_id
                             GROUP BY c.clan_id
                             ORDER BY wins DESC,xp DESC,members DESC,c.clan_id ASC LIMIT 5""").fetchall()
    if row:
        current = f"🏷️ کلن تو: <b>{html.escape(row['name'])}</b> | شناسه {row['clan_id']} | اعضا {row['members']}"
    else:
        current = "هنوز عضو کلنی نیستی. برای ساخت: «ساخت کلن بنگ نام‌کلن»"
    lines = ["👥 <b>کلن‌های BANG</b>", current, "━━━━━━━━━━━━━━━━━━━━"]
    lines.extend(f"{i}. {html.escape(x['name'])} — {x['wins']} برد تیمی | {x['members']} عضو | شناسه {x['clan_id']}"
                 for i, x in enumerate(top, 1))
    return "\n".join(lines)


def _create_clan(user_id, name):
    name = " ".join(str(name or "").split()).strip()[:24]
    if len(name) < 3 or any(ch in name for ch in "<>\n\r"):
        return False, "نام کلن باید ۳ تا ۲۴ نویسهٔ ساده باشد."
    with _db() as con:
        existing = con.execute("SELECT clan_id FROM mg_bang_clan_members WHERE user_id=?", (str(user_id),)).fetchone()
        if existing:
            return False, "برای ساخت کلن، ابتدا باید از کلن فعلی خارج شوی."
        try:
            cur = con.execute("INSERT INTO mg_bang_clans(name,owner_id,created_at) VALUES(?,?,?)",
                              (name, str(user_id), time.time()))
        except sqlite3.IntegrityError:
            return False, "این نام کلن قبلاً ثبت شده است."
        clan_id = cur.lastrowid
        con.execute("INSERT INTO mg_bang_clan_members(user_id,clan_id,joined_at) VALUES(?,?,?)",
                    (str(user_id), clan_id, time.time()))
    return True, f"کلن «{html.escape(name)}» با شناسه {clan_id} ساخته شد."


def _leave_clan(user_id):
    with _db() as con:
        row = con.execute(
            "SELECT c.clan_id,c.owner_id FROM mg_bang_clans c JOIN mg_bang_clan_members m ON m.clan_id=c.clan_id WHERE m.user_id=?",
            (str(user_id),),
        ).fetchone()
        if not row:
            return False, "عضو هیچ کلنی نیستی."
        members = con.execute(
            "SELECT user_id FROM mg_bang_clan_members WHERE clan_id=? ORDER BY joined_at,user_id",
            (row["clan_id"],),
        ).fetchall()
        con.execute("DELETE FROM mg_bang_clan_members WHERE user_id=?", (str(user_id),))
        if str(row["owner_id"]) == str(user_id):
            successor = next((m["user_id"] for m in members if str(m["user_id"]) != str(user_id)), None)
            if successor:
                con.execute("UPDATE mg_bang_clans SET owner_id=? WHERE clan_id=?", (successor, row["clan_id"]))
            else:
                con.execute("DELETE FROM mg_bang_clans WHERE clan_id=?", (row["clan_id"],))
    return True, "از کلن خارج شدی."


def _join_clan(user_id, clan_id):
    try:
        clan_id = int(clan_id)
    except (TypeError, ValueError):
        return False, "شناسه کلن معتبر نیست."
    with _db() as con:
        if con.execute("SELECT 1 FROM mg_bang_clan_members WHERE user_id=?", (str(user_id),)).fetchone():
            return False, "در حال حاضر عضو یک کلن هستی."
        if not con.execute("SELECT 1 FROM mg_bang_clans WHERE clan_id=?", (clan_id,)).fetchone():
            return False, "کلن موردنظر پیدا نشد."
        members = con.execute("SELECT COUNT(*) FROM mg_bang_clan_members WHERE clan_id=?", (clan_id,)).fetchone()[0]
        if members >= 20:
            return False, "ظرفیت کلن (۲۰ عضو) تکمیل است."
        con.execute("INSERT INTO mg_bang_clan_members(user_id,clan_id,joined_at) VALUES(?,?,?)",
                    (str(user_id), clan_id, time.time()))
    return True, "با موفقیت به کلن پیوستی."


def _history_text(user_id):
    with _db() as con:
        rows = con.execute(
            "SELECT room_id,winner_id,finished_at,payload_json FROM mg_bang_results ORDER BY finished_at DESC LIMIT 200"
        ).fetchall()
    own = []
    for row in rows:
        try:
            players = json.loads(row["payload_json"]).get("players", [])
        except (TypeError, ValueError):
            continue
        if any(str(p.get("id")) == str(user_id) for p in players):
            own.append((row, str(row["winner_id"]) == str(user_id)))
        if len(own) >= 10:
            break
    lines = ["🗂️ <b>تاریخچه مسابقات BANG</b>", "━━━━━━━━━━━━━━━━━━━━"]
    if not own:
        lines.append("هنوز مسابقه تکمیل‌شده‌ای برای این حساب ثبت نشده است.")
    for row, won in own:
        date = time.strftime("%Y-%m-%d %H:%M", time.gmtime(row["finished_at"]))
        lines.append(f"{'🏆 برد' if won else '🎮 حضور'} | {date} | اتاق {html.escape(row['room_id'])}")
    return "\n".join(lines)


def _profile_text(user_id):
    with _db() as con:
        row = con.execute("SELECT * FROM mg_bang_profiles WHERE user_id=?", (str(user_id),)).fetchone()
        rank = con.execute(
            "SELECT COUNT(*)+1 AS rank FROM mg_bang_profiles WHERE wins>(SELECT wins FROM mg_bang_profiles WHERE user_id=?) OR (wins=(SELECT wins FROM mg_bang_profiles WHERE user_id=?) AND xp>(SELECT xp FROM mg_bang_profiles WHERE user_id=?))",
            (str(user_id), str(user_id), str(user_id)),
        ).fetchone() if row else None
    if not row:
        return "هنوز آماری ثبت نشده؛ یک مسابقه BANG بازی کن."
    p = dict(row)
    level = int(p["xp"]) // 250 + 1
    rate = (100.0 * p["wins"] / p["played"]) if p["played"] else 0.0
    return (
        "💠 <b>پروفایل رقابتی BANG</b>\n━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 {html.escape(p['display_name'])}\n"
        f"🏅 سطح {level} | {level * 250 - int(p['xp'])} XP تا سطح بعد\n"
        f"🏆 رتبه کلی: {rank['rank']}\n"
        f"🎮 مسابقات: {p['played']} | برد: {p['wins']} | باخت: {p['losses']}\n"
        f"📊 نرخ برد: {rate:.1f}%\n✨ تجربه کل: {p['xp']} XP"
    )


def _season_leaderboard_text():
    now = time.gmtime()
    start = calendar.timegm((now.tm_year, now.tm_mon, 1, 0, 0, 0))
    with _db() as con:
        rows = con.execute(
            "SELECT winner_id,payload_json FROM mg_bang_results WHERE finished_at>=? ORDER BY finished_at DESC",
            (start,),
        ).fetchall()
    scores = {}
    for result in rows:
        try:
            players = json.loads(result["payload_json"]).get("players", [])
        except (TypeError, ValueError):
            continue
        winner = str(result["winner_id"])
        for player in players:
            uid = str(player.get("id", ""))
            if not uid:
                continue
            item = scores.setdefault(uid, {"name": str(player.get("name", "بازیکن"))[:48],
                                           "played": 0, "wins": 0, "points": 0})
            item["played"] += 1
            if uid == winner:
                item["wins"] += 1
                item["points"] += 3
            else:
                item["points"] += 1
    ordered = sorted(scores.values(), key=lambda x: (x["points"], x["wins"], -x["played"]), reverse=True)[:10]
    month = f"{now.tm_year:04d}-{now.tm_mon:02d}"
    lines = [f"🏅 <b>لیگ ماهانه BANG | {month}</b>", "━━━━━━━━━━━━━━━━━━━━"]
    if not ordered:
        lines.append("در فصل جاری هنوز مسابقه تکمیل‌شده‌ای ثبت نشده است.")
    for i, item in enumerate(ordered, 1):
        lines.append(f"{i}. <b>{html.escape(item['name'])}</b> — {item['points']} امتیاز | {item['wins']} برد | {item['played']} مسابقه")
    lines.append("امتیاز فصل: ۳ برای برد و ۱ برای حضور در مسابقه تکمیل‌شده.")
    return "\n".join(lines)


def _leaderboard_text():
    with _db() as con:
        rows = con.execute("SELECT display_name,wins,played,xp FROM mg_bang_profiles ORDER BY wins DESC,xp DESC,played ASC LIMIT 10").fetchall()
    lines = ["🏆 <b>رتبه‌بندی BANG</b>", "━━━━━━━━━━━━━━━━━━━━"]
    lines.extend(f"{i}. {html.escape(row['display_name'])} — {row['wins']} برد / {row['played']} مسابقه | XP {row['xp']}"
                 for i, row in enumerate(rows, 1))
    if not rows:
        lines.append("هنوز رتبه‌ای ثبت نشده است.")
    return "\n".join(lines)




# ----------------------- Competitive tournament system -----------------------

def _tournament_get(tournament_id):
    with _db() as con:
        row = con.execute("SELECT * FROM mg_bang_tournaments WHERE tournament_id=?",
                          (str(tournament_id),)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["data"] = json.loads(item.pop("data_json"))
    return item


def _tournament_save(tournament):
    now = time.time()
    with _db() as con:
        con.execute("""INSERT INTO mg_bang_tournaments
            (tournament_id,chat_id,host_id,status,data_json,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(tournament_id) DO UPDATE SET
            status=excluded.status,data_json=excluded.data_json,updated_at=excluded.updated_at""",
            (tournament["tournament_id"], str(tournament["chat_id"]), str(tournament["host_id"]),
             tournament["status"], json.dumps(tournament["data"], ensure_ascii=False),
             tournament.get("created_at", now), now))


def _tournament_active(chat_id):
    with _db() as con:
        row = con.execute("""SELECT tournament_id FROM mg_bang_tournaments
            WHERE chat_id=? AND status IN ('registration','running')
            ORDER BY created_at DESC LIMIT 1""", (str(chat_id),)).fetchone()
    return _tournament_get(row["tournament_id"]) if row else None


def _tournament_text(tournament):
    data = tournament["data"]
    players = data.get("players", [])
    status = {"registration": "ثبت‌نام باز", "running": "در حال برگزاری",
              "finished": "پایان‌یافته", "cancelled": "لغوشده"}.get(tournament["status"], tournament["status"])
    lines = ["🏆 <b>MASIH BANG | تورنمنت حذفی</b>",
             "━━━━━━━━━━━━━━━━━━━━",
             f"شناسه: <code>{html.escape(tournament['tournament_id'])}</code>",
             f"وضعیت: <b>{status}</b>",
             f"شرکت‌کنندگان: {len(players)}/۱۶"]
    for i, player in enumerate(players, 1):
        lines.append(f"{i}. {html.escape(str(player.get('name', 'بازیکن')))}")
    if tournament["status"] == "running":
        rounds = data.get("rounds", [])
        if rounds:
            lines += ["", f"مرحله جاری: {len(rounds)}"]
            for match in rounds[-1]:
                a = match.get("p1") or "استراحت"
                b = match.get("p2") or "استراحت"
                winner = match.get("winner")
                lines.append(f"• {html.escape(str(a.get('name','؟') if isinstance(a,dict) else a))} × "
                             f"{html.escape(str(b.get('name','؟') if isinstance(b,dict) else b))}"
                             + (f" — برنده: {html.escape(str(winner.get('name','؟')))}" if isinstance(winner, dict) else ""))
    if tournament["status"] == "finished":
        champion = data.get("champion") or {}
        lines += ["", f"🥇 قهرمان: <b>{html.escape(str(champion.get('name', 'نامشخص')))}</b>"]
    lines.append("امتیازها فقط مجازی‌اند و هیچ شرط مالی یا جایزه نقدی وجود ندارد.")
    return "\n".join(lines)


def _tournament_keyboard(tournament):
    tid = tournament["tournament_id"]
    if tournament["status"] == "registration":
        return [[_btn("➕ ثبت‌نام در تورنمنت", f"bang:tourney:join:{tid}")],
                [_btn("▶️ بستن ثبت‌نام و شروع", f"bang:tourney:start:{tid}"),
                 _btn("🔄 تازه‌سازی", f"bang:tourney:refresh:{tid}")]]
    return [[_btn("📊 مشاهده جدول تورنمنت", f"bang:tourney:refresh:{tid}")]]

    
def create_tournament(bot, message):
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    chat_id = chat.get("id")
    if chat.get("type") not in ("group", "supergroup"):
        _send(bot, chat_id, "🏆 تورنمنت BANG را از داخل گروه ایجاد کن.")
        return True
    existing = _tournament_active(chat_id)
    if existing:
        _send(bot, chat_id, _tournament_text(existing), _tournament_keyboard(existing))
        return True
    from moderation_service import ensure_group_trial
    if not ensure_group_trial(bot, message):
        return True
    uid = str(sender.get("id", ""))
    name = sender.get("first_name") or sender.get("username") or "بازیکن"
    tid = uuid.uuid4().hex[:8]
    tournament = {"tournament_id": tid, "chat_id": str(chat_id), "host_id": uid,
                  "status": "registration", "created_at": time.time(),
                  "data": {"players": [{"id": uid, "name": str(name)[:48]}], "rounds": []}}
    _tournament_save(tournament)
    _send(bot, chat_id, _tournament_text(tournament), _tournament_keyboard(tournament))
    return True


def _start_tournament_match(bot, tournament, match):
    if _active(tournament["chat_id"]):
        return False
    p1, p2 = match.get("p1"), match.get("p2")
    if not p1 or not p2:
        return False
    rid = uuid.uuid4().hex[:8]
    players = [{"id": str(p["id"]), "name": str(p.get("name", "بازیکن"))[:48],
                "hp": 100, "shield": 0, "energy": 3, "wins": 0} for p in (p1, p2)]
    room = {"room_id": rid, "chat_id": str(tournament["chat_id"]),
            "host_id": str(tournament["host_id"]), "state": "active",
            "created_at": time.time(),
            "data": {"players": players, "turn": 0, "round": 1, "last_target": "",
                     "history": [], "tournament_id": tournament["tournament_id"],
                     "tournament_round": len(tournament["data"]["rounds"]),
                     "tournament_match": match["match_no"]}}
    random.shuffle(room["data"]["players"])
    _save(room)
    match["room_id"] = rid
    match["status"] = "active"
    _tournament_save(tournament)
    _publish(bot, room)
    _send(bot, tournament["chat_id"],
          f"⚔️ مسابقه مرحله {room['data']['tournament_round']} تورنمنت آغاز شد: "
          f"<b>{html.escape(p1['name'])}</b> در برابر <b>{html.escape(p2['name'])}</b>")
    return True


def _advance_tournament(bot, tournament):
    if tournament["status"] != "running":
        return
    while True:
        rounds = tournament["data"].setdefault("rounds", [])
        if not rounds:
            return
        current = rounds[-1]
        pending = next((m for m in current if m["status"] == "pending"), None)
        if pending:
            if _active(tournament["chat_id"]):
                _tournament_save(tournament)
                return
            _start_tournament_match(bot, tournament, pending)
            return
        if any(m["status"] == "active" for m in current):
            _tournament_save(tournament)
            return
        winners = [m.get("winner") for m in current if m.get("winner")]
        if len(winners) == 1:
            tournament["status"] = "finished"
            tournament["data"]["champion"] = winners[0]
            _tournament_save(tournament)
            _send(bot, tournament["chat_id"],
                  f"🏆 تورنمنت BANG به پایان رسید! قهرمان: <b>{html.escape(winners[0]['name'])}</b>")
            return
        if not winners:
            tournament["status"] = "cancelled"
            _tournament_save(tournament)
            _send(bot, tournament["chat_id"], "⚠️ تورنمنت به دلیل نبود نتیجه معتبر متوقف شد.")
            return
        next_round = []
        for index in range(0, len(winners), 2):
            p1 = winners[index]
            p2 = winners[index + 1] if index + 1 < len(winners) else None
            match = {"match_no": len(next_round) + 1, "p1": p1, "p2": p2,
                     "winner": p1 if p2 is None else None,
                     "status": "complete" if p2 is None else "pending", "room_id": None}
            next_round.append(match)
        rounds.append(next_round)
        _tournament_save(tournament)


def _tournament_match_finished(room, winner_id):
    tournament_id = room.get("data", {}).get("tournament_id")
    if not tournament_id:
        return
    tournament = _tournament_get(tournament_id)
    if not tournament or tournament["status"] != "running":
        return
    round_index = int(room["data"].get("tournament_round", 0)) - 1
    match_no = int(room["data"].get("tournament_match", 0))
    rounds = tournament["data"].get("rounds", [])
    if round_index < 0 or round_index >= len(rounds):
        return
    match = next((m for m in rounds[round_index] if int(m.get("match_no", 0)) == match_no), None)
    if not match or match["status"] == "complete":
        return
    winner = next((p for p in (match.get("p1"), match.get("p2"))
                   if p and str(p.get("id")) == str(winner_id)), None)
    if not winner:
        tournament["status"] = "cancelled"
        tournament["data"]["cancel_reason"] = "match_without_valid_winner"
        _tournament_save(tournament)
        return
    match["winner"] = winner
    match["status"] = "complete"
    _tournament_save(tournament)
    # A match has ended; the next one is launched by the tick handler or
    # immediately when this chat has no other active BANG room.
    tournament["_needs_advance"] = True


def tournament_tick(bot):
    with _db() as con:
        rows = con.execute("""SELECT tournament_id FROM mg_bang_tournaments
            WHERE status='running' ORDER BY created_at ASC""").fetchall()
    for row in rows:
        tournament = _tournament_get(row["tournament_id"])
        if tournament:
            _advance_tournament(bot, tournament)


def _owner_matches(sender):
    uid = str((sender or {}).get("id") or "")
    username = str((sender or {}).get("username") or "").lstrip("@").casefold()
    return (bool(OWNER_ID) and uid == str(OWNER_ID)) or (bool(OWNER_USERNAME) and username == OWNER_USERNAME)


def _transfer_bang_xp(bot, message, text):
    """Owner-only, atomic XP transfer with a mandatory audit reason."""
    import re
    match = re.fullmatch(
        r"انتقال بنگ\s+(\d+)\s+(\d+)\s+(\d+)\s+دلیل\s+(.{3,240})",
        text, flags=re.IGNORECASE,
    )
    if not match:
        _send(bot, (message.get("chat") or {}).get("id"),
              "⚠️ قالب دستور نادرست است.\nنمونه: انتقال بنگ ۱۲۳ ۴۵۶ ۲۰ دلیل اصلاح امتیاز مسابقه")
        return True
    source_id, target_id, amount_text, reason = match.groups()
    amount = int(amount_text)
    chat_id = str((message.get("chat") or {}).get("id") or "")
    sender = message.get("from") or {}
    if not _owner_matches(sender):
        _send(bot, chat_id, "⛔ این عملیات فقط در اختیار مالک اصلی ربات است.")
        return True
    if source_id == target_id or amount <= 0 or amount > 100000:
        _send(bot, chat_id, "⚠️ شناسه‌ها باید متفاوت و مقدار انتقال بین ۱ تا ۱۰۰٬۰۰۰ XP باشد.")
        return True
    reason = reason.strip()
    if len(reason) < 3:
        _send(bot, chat_id, "⚠️ ثبت دلیل معتبر الزامی است.")
        return True
    try:
        with _db() as con:
            con.execute("BEGIN IMMEDIATE")
            source = con.execute("SELECT xp,display_name FROM mg_bang_profiles WHERE user_id=?",
                                 (source_id,)).fetchone()
            target = con.execute("SELECT xp,display_name FROM mg_bang_profiles WHERE user_id=?",
                                 (target_id,)).fetchone()
            if source is None or target is None:
                _send(bot, chat_id, "⚠️ هر دو بازیکن باید ابتدا در BANG پروفایل ثبت‌شده داشته باشند.")
                return True
            if int(source["xp"]) < amount:
                _send(bot, chat_id, f"⚠️ موجودی مبدا کافی نیست؛ موجودی فعلی: <b>{int(source['xp'])} XP</b>.")
                return True
            con.execute("UPDATE mg_bang_profiles SET xp=xp-?,updated_at=? WHERE user_id=?",
                        (amount, time.time(), source_id))
            con.execute("UPDATE mg_bang_profiles SET xp=xp+?,updated_at=? WHERE user_id=?",
                        (amount, time.time(), target_id))
            con.execute(
                "INSERT INTO mg_bang_events(room_id,actor_id,event_type,payload_json,created_at) VALUES(?,?,?,?,?)",
                ("manual-transfer", str(sender.get("id") or ""), "xp_transfer",
                 json.dumps({"from": source_id, "to": target_id, "amount": amount,
                             "reason": reason[:240], "chat_id": chat_id}, ensure_ascii=False),
                 time.time()),
            )
        _send(bot, chat_id,
              "💠 <b>انتقال امتیاز BANG با موفقیت ثبت شد</b>\n"
              "━━━━━━━━━━━━━━━━━━━━\n"
              f"➖ مبدا: <b>{html.escape(source['display_name'])}</b> (<code>{source_id}</code>)\n"
              f"➕ مقصد: <b>{html.escape(target['display_name'])}</b> (<code>{target_id}</code>)\n"
              f"⚡ مقدار انتقال: <b>{amount} XP</b>\n"
              f"📝 دلیل ثبت‌شده: {html.escape(reason[:240])}\n"
              "🔐 عملیات در دفتر رویدادهای BANG ثبت شد.")
    except Exception:
        log.exception("BANG XP transfer failed")
        _send(bot, chat_id, "⚠️ انتقال انجام نشد؛ هیچ موفقیتی تأیید نشده است.")
    return True



QUICK_BANG_COOLDOWN = 300
QUICK_BANG_POINTS = 2


def observe_group_user(message):
    """Remember users who have spoken in each group for random quick-BANG rounds."""
    chat = message.get("chat") or {}
    sender = message.get("from") or message.get("from_user") or {}
    if chat.get("type") not in ("group", "supergroup") or not chat.get("id"):
        return False
    if not sender.get("id") or sender.get("is_bot"):
        return False
    name = str(sender.get("first_name") or sender.get("username") or "بازیکن")[:48]
    with _db() as con:
        con.execute("""INSERT INTO mg_bang_quick_players(chat_id,user_id,display_name,last_seen)
            VALUES(?,?,?,?) ON CONFLICT(chat_id,user_id) DO UPDATE SET
            display_name=excluded.display_name,last_seen=excluded.last_seen""",
            (str(chat["id"]), str(sender["id"]), name, time.time()))
    return True


def _quick_bang(bot, message):
    """Instant text-only group shot; score changes are virtual and group-scoped."""
    chat = message.get("chat") or {}
    sender = message.get("from") or message.get("from_user") or {}
    chat_id = str(chat.get("id") or "")
    shooter_id = str(sender.get("id") or "")
    shooter_name = str(sender.get("first_name") or sender.get("username") or "بازیکن")[:48]
    reply = message.get("reply_to_message") or message.get("reply_to") or {}
    target_sender = reply.get("from") or reply.get("from_user") or reply.get("sender") or {}
    target_id = str(target_sender.get("id") or "")
    target_name = str(target_sender.get("first_name") or target_sender.get("username") or "بازیکن")[:48]
    now = time.time()
    source_message_id = str(message.get("message_id") or message.get("id") or "")
    error = ""
    mode = "random_four"
    losers = []
    winners = []
    score_rows = []

    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        if source_message_id:
            duplicate = con.execute(
                "SELECT 1 FROM mg_bang_quick_events WHERE chat_id=? AND source_message_id=?",
                (chat_id, source_message_id),
            ).fetchone()
            if duplicate:
                return True
        cooldown = con.execute("SELECT last_shot FROM mg_bang_quick_cooldowns WHERE user_id=?",
                               (shooter_id,)).fetchone()
        if cooldown and now - float(cooldown["last_shot"]) < QUICK_BANG_COOLDOWN:
            remaining = max(1, int(QUICK_BANG_COOLDOWN - (now - float(cooldown["last_shot"])) + 0.999))
            error = f"⏳ هنوز زمان شلیک بعدی نرسیده؛ {remaining} ثانیه دیگر دوباره امتحان کن."
        else:
            con.execute("""INSERT INTO mg_bang_quick_players(chat_id,user_id,display_name,last_seen)
                VALUES(?,?,?,?) ON CONFLICT(chat_id,user_id) DO UPDATE SET
                display_name=excluded.display_name,last_seen=excluded.last_seen""",
                (chat_id, shooter_id, shooter_name, now))
            if target_id:
                if target_id == shooter_id or target_sender.get("is_bot"):
                    error = "⚠️ برای دوئل، باید به پیام یک عضو دیگر پاسخ بدهی."
                else:
                    mode = "reply_duel"
                    con.execute("""INSERT INTO mg_bang_quick_players(chat_id,user_id,display_name,last_seen)
                        VALUES(?,?,?,?) ON CONFLICT(chat_id,user_id) DO UPDATE SET
                        display_name=excluded.display_name,last_seen=excluded.last_seen""",
                        (chat_id, target_id, target_name, now))
                    pair = [(shooter_id, shooter_name), (target_id, target_name)]
                    loser = random.choice(pair)
                    winner = pair[1] if loser == pair[0] else pair[0]
                    losers, winners = [loser], [winner]
            else:
                rows = con.execute("""SELECT user_id,display_name FROM mg_bang_quick_players
                    WHERE chat_id=? AND last_seen>=? ORDER BY last_seen DESC""",
                    (chat_id, now - 30 * 86400)).fetchall()
                participants = [(str(row["user_id"]), str(row["display_name"])) for row in rows]
                if len(participants) < 4:
                    error = "⚠️ برای شلیک آزاد، حداقل ۴ عضو باید قبلاً در این گروه پیام داده باشند؛ هنوز بازیکن کافی ثبت نشده است."
                else:
                    # The player who issued the command must always be part of
                    # the round; the other three places are drawn from this group.
                    shooter = next((item for item in participants if item[0] == shooter_id), None)
                    pool = [item for item in participants if item[0] != shooter_id]
                    if shooter is None or len(pool) < 3:
                        error = "⚠️ بازیکن کافی برای این دور وجود ندارد؛ حداقل چهار عضو فعال لازم است."
                    else:
                        selected = [shooter] + random.sample(pool, 3)
                        losers, winners = selected[:2], selected[2:]

            if not error:
                con.execute("""INSERT INTO mg_bang_quick_cooldowns(user_id,last_shot,chat_id)
                    VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET
                    last_shot=excluded.last_shot,chat_id=excluded.chat_id""",
                    (shooter_id, now, chat_id))
                affected = losers + winners
                for user_id, display_name in affected:
                    row = con.execute("""SELECT score FROM mg_bang_quick_scores
                        WHERE chat_id=? AND user_id=?""", (chat_id, user_id)).fetchone()
                    before = int(row["score"]) if row else 0
                    delta = -QUICK_BANG_POINTS if (user_id, display_name) in losers else QUICK_BANG_POINTS
                    con.execute("""INSERT INTO mg_bang_quick_scores(chat_id,user_id,display_name,score,updated_at)
                        VALUES(?,?,?,?,?) ON CONFLICT(chat_id,user_id) DO UPDATE SET
                        display_name=excluded.display_name,score=score+?,updated_at=excluded.updated_at""",
                        (chat_id, user_id, display_name, delta, now, delta))
                    score_rows.append({"user_id": user_id, "name": display_name,
                                       "before": before, "delta": delta, "after": before + delta})
                reason = ("قرعه‌ی تصادفی مستقل میان شلیک‌کننده و فردی که پیامش ریپلای شده؛ "
                          "یکی ۲ امتیاز مجازی می‌گیرد و دیگری ۲ امتیاز مجازی از دست می‌دهد."
                          if mode == "reply_duel" else
                          "چهار عضو فعالِ ثبت‌شده در همین گروه به‌صورت تصادفی انتخاب شدند؛ "
                          "دو نفر ۲ امتیاز مجازی می‌گیرند و دو نفر ۲ امتیاز مجازی از دست می‌دهند.")
                details = {"participants": score_rows, "selection": "random",
                           "cooldown_seconds": QUICK_BANG_COOLDOWN,
                           "points_per_player": QUICK_BANG_POINTS}
                cur = con.execute("""INSERT INTO mg_bang_quick_events
                    (chat_id,shooter_id,mode,losers_json,winners_json,reason,created_at,details_json,source_message_id)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (chat_id, shooter_id, mode,
                     json.dumps(losers, ensure_ascii=False),
                     json.dumps(winners, ensure_ascii=False), reason, now,
                     json.dumps(details, ensure_ascii=False),
                     source_message_id or None))
                event_ref = f"BANG-{int(cur.lastrowid):06d}"

    if error:
        _send(bot, chat_id, error)
        return True

    def format_players(items, sign):
        return "\n".join(
            f"{'➖' if sign < 0 else '➕'} <b>{html.escape(name)}</b> — "
            f"{sign * QUICK_BANG_POINTS:+d} امتیاز"
            for _, name in items
        )

    detail_lines = [
        f"{'🟢' if item['delta'] > 0 else '🔴'} <b>{html.escape(item['name'])}</b>  "
        f"<code>{item['before']:+d}</code>  ⟶  "
        f"<b>{item['after']:+d}</b>  <i>({item['delta']:+d})</i>"
        for item in score_rows
    ]
    winners_text = "  •  ".join(html.escape(name) for _, name in winners)
    losers_text = "  •  ".join(html.escape(name) for _, name in losers)
    description = ("⚔️ <b>دوئل ریپلای | رو در رو</b>" if mode == "reply_duel"
                   else "🎲 <b>میدان آزاد | انتخاب تصادفی چهار بازیکن</b>")
    result = (
        "╭━━━ 💠 <b>MASIH BANG ARENA</b> ━━━╮\n"
        f"   <i>گزارش رسمی میدان | {event_ref}</i>\n"
        "╰━━━━━━━━━━━━━━━━━━━━╯\n\n"
        f"🎮 <b>{description}</b>\n"
        f"🎯 آغازگر حرکت: <b>{html.escape(shooter_name)}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "💥 <b>نتیجه میدان</b>\n"
        f"🟢 برندگان: {winners_text}\n"
        f"🔴 بازندگان: {losers_text}\n"
        "✨ <b>پَخ! امتیازها به‌روزرسانی شدند.</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "🏅 <b>تغییر امتیاز بازیکنان</b>\n"
        + "\n".join(detail_lines) + "\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 <b>منطق نتیجه:</b> {html.escape(reason)}\n"
        "⏳ زمان استراحت شلیک‌کننده: <b>۵ دقیقه</b>\n"
        "<i>امتیازها مجازی‌اند و رتبه‌بندی فقط برای همین گروه محاسبه می‌شود.</i>"
    )
    _send(bot, chat_id, result)
    return True


def _quick_bang_history_text(chat_id, user_id=None):
    query = """SELECT event_id,mode,created_at,details_json FROM mg_bang_quick_events
               WHERE chat_id=?"""
    params = [str(chat_id)]
    if user_id is not None:
        query += " AND (shooter_id=? OR details_json LIKE ?)"
        params.extend([str(user_id), f'%"{str(user_id)}"%'])
    query += " ORDER BY event_id DESC LIMIT 10"
    with _db() as con:
        rows = con.execute(query, params).fetchall()
    title = "📚 <b>تاریخچه شلیک‌های من</b>" if user_id is not None else "📚 <b>تاریخچه BANG این گروه</b>"
    lines = [title, "━━━━━━━━━━━━━━━━━━━━"]
    if not rows:
        lines.append("هنوز رویدادی برای نمایش ثبت نشده است.")
    for row in rows:
        mode = "دوئل ریپلای" if row["mode"] == "reply_duel" else "شلیک آزاد"
        stamp = time.strftime("%Y/%m/%d %H:%M", time.localtime(float(row["created_at"])))
        lines.append(f"• <code>BANG-{int(row['event_id']):06d}</code> | {mode} | {stamp}")
        try:
            details = json.loads(row["details_json"] or "{}")
        except (TypeError, ValueError):
            details = {}
        for player in details.get("participants", []):
            if user_id is None or str(player.get("user_id")) == str(user_id):
                lines.append(f"  └ {html.escape(str(player.get('name', 'بازیکن')))}: {int(player.get('before', 0))} ← {int(player.get('after', 0))}")
    return "\n".join(lines)


def _quick_bang_leaderboard_text(chat_id):
    with _db() as con:
        rows = con.execute("""SELECT display_name,score FROM mg_bang_quick_scores
            WHERE chat_id=? ORDER BY score DESC,updated_at ASC,user_id ASC LIMIT 10""",
            (str(chat_id),)).fetchall()
    lines = ["🏆 <b>جدول امتیاز BANG | همین گروه</b>", "━━━━━━━━━━━━━━━━━━━━"]
    if not rows:
        lines.append("هنوز امتیازی ثبت نشده است.")
    for index, row in enumerate(rows, 1):
        medal = "🥇" if index == 1 else "🥈" if index == 2 else "🥉" if index == 3 else f"{index}."
        lines.append(f"{medal} <b>{html.escape(row['display_name'])}</b> — {int(row['score']):+d} امتیاز")
    lines += ["", "<i>رتبه‌بندی فقط بر اساس امتیازهای مجازی همین گروه است.</i>"]
    return "\n".join(lines)


def _quick_bang_period_start(period, now=None):
    now = time.time() if now is None else float(now)
    local = time.localtime(now)
    if period == "daily":
        parts = (local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1)
    elif period == "weekly":
        return time.mktime((
            local.tm_year, local.tm_mon, local.tm_mday - local.tm_wday,
            0, 0, 0, 0, 0, -1,
        ))
    elif period == "monthly":
        parts = (local.tm_year, local.tm_mon, 1, 0, 0, 0, 0, 0, -1)
    else:
        raise ValueError("unsupported BANG period")
    return time.mktime(parts)



def _quick_bang_daily_report_text(chat_id, now=None):
    now = time.time() if now is None else float(now)
    start = _quick_bang_period_start("daily", now)
    local_start = time.localtime(start)
    next_day = time.mktime((
        local_start.tm_year, local_start.tm_mon, local_start.tm_mday + 1,
        0, 0, 0, 0, 0, -1,
    ))
    with _db() as con:
        rows = con.execute("""SELECT event_id,mode,created_at,details_json
            FROM mg_bang_quick_events
            WHERE chat_id=? AND created_at>=? AND created_at<?
            ORDER BY event_id DESC""",
            (str(chat_id), start, next_day)).fetchall()

    players = {}
    total_gain = total_loss = 0
    for row in rows:
        try:
            details = json.loads(row["details_json"] or "{}")
        except (TypeError, ValueError):
            continue
        for participant in details.get("participants", []):
            uid = str(participant.get("user_id") or "")
            if not uid:
                continue
            delta = int(participant.get("delta", 0))
            item = players.setdefault(uid, {
                "name": str(participant.get("name") or "بازیکن"),
                "events": 0, "wins": 0, "losses": 0, "net": 0,
            })
            item["name"] = str(participant.get("name") or item["name"])
            item["events"] += 1
            item["wins"] += int(delta > 0)
            item["losses"] += int(delta < 0)
            item["net"] += delta
            total_gain += max(0, delta)
            total_loss += abs(min(0, delta))

    date_label = time.strftime("%Y/%m/%d", local_start)
    lines = [
        f"📊 <b>گزارش روزانه BANG | {date_label}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🎯 تعداد رویدادها: <b>{len(rows)}</b>",
        f"👥 شرکت‌کنندگان یکتا: <b>{len(players)}</b>",
        f"➕ مجموع امتیازهای کسب‌شده: <b>{total_gain}</b>",
        f"➖ مجموع امتیازهای ازدست‌رفته: <b>{total_loss}</b>",
        f"⚖️ تغییر خالص امتیازها: <b>{total_gain - total_loss:+d}</b>",
        "",
        "🏅 <b>بازیکنان برتر امروز</b>",
    ]
    ranked = sorted(
        players.values(),
        key=lambda item: (-item["net"], -item["wins"], item["name"]),
    )[:5]
    if not ranked:
        lines.append("امروز هنوز رویدادی ثبت نشده است.")
    else:
        for index, item in enumerate(ranked, 1):
            lines.append(
                f"{index}. <b>{html.escape(item['name'])}</b> — "
                f"{item['net']:+d} امتیاز | {item['wins']} برد | {item['losses']} باخت"
            )
    lines += ["", "<i>این گزارش فقط رویدادها و امتیازهای مجازی همین گروه را محاسبه می‌کند.</i>"]
    return "\n".join(lines)


def _quick_bang_weekly_report_text(chat_id, now=None):
    now = time.time() if now is None else float(now)
    start = _quick_bang_period_start("weekly", now)
    week_start = time.localtime(start)
    end = time.mktime((
        week_start.tm_year, week_start.tm_mon, week_start.tm_mday + 7,
        0, 0, 0, 0, 0, -1,
    ))
    day_starts = [
        time.mktime((
            week_start.tm_year, week_start.tm_mon, week_start.tm_mday + offset,
            0, 0, 0, 0, 0, -1,
        ))
        for offset in range(7)
    ]
    day_names = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه",
                 "جمعه", "شنبه", "یکشنبه")
    with _db() as con:
        rows = con.execute("""SELECT event_id,created_at,details_json
            FROM mg_bang_quick_events
            WHERE chat_id=? AND created_at>=? AND created_at<?
            ORDER BY event_id DESC""",
            (str(chat_id), start, end)).fetchall()

    players = {}
    daily_counts = [0] * 7
    total_gain = total_loss = 0
    for row in rows:
        event_time = float(row["created_at"])
        day_index = next((
            index for index, day_start in enumerate(day_starts)
            if day_start <= event_time < (
                day_starts[index + 1] if index < 6 else end
            )
        ), None)
        if day_index is not None:
            daily_counts[day_index] += 1
        try:
            details = json.loads(row["details_json"] or "{}")
        except (TypeError, ValueError):
            continue
        for participant in details.get("participants", []):
            uid = str(participant.get("user_id") or "")
            if not uid:
                continue
            delta = int(participant.get("delta", 0))
            item = players.setdefault(uid, {
                "name": str(participant.get("name") or "بازیکن"),
                "events": 0, "wins": 0, "losses": 0, "net": 0,
            })
            item["name"] = str(participant.get("name") or item["name"])
            item["events"] += 1
            item["wins"] += int(delta > 0)
            item["losses"] += int(delta < 0)
            item["net"] += delta
            total_gain += max(0, delta)
            total_loss += abs(min(0, delta))

    week_label = time.strftime("%Y/%m/%d", time.localtime(start))
    lines = [
        f"📈 <b>گزارش هفتگی BANG | شروع {week_label}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🎯 مجموع رویدادها: <b>{len(rows)}</b>",
        f"👥 بازیکنان فعال یکتا: <b>{len(players)}</b>",
        f"➕ امتیازهای کسب‌شده: <b>{total_gain}</b>",
        f"➖ امتیازهای ازدست‌رفته: <b>{total_loss}</b>",
        f"⚖️ تغییر خالص: <b>{total_gain - total_loss:+d}</b>",
        "",
        "🗓 <b>توزیع رویدادها در روزهای هفته</b>",
    ]
    for day, count in zip(day_names, daily_counts):
        lines.append(f"• {day}: <b>{count}</b> رویداد")
    lines += ["", "🏆 <b>۵ بازیکن برتر هفته</b>"]
    ranked = sorted(
        players.values(),
        key=lambda item: (-item["net"], -item["wins"], item["name"]),
    )[:5]
    if not ranked:
        lines.append("در این هفته هنوز رویدادی ثبت نشده است.")
    else:
        for index, item in enumerate(ranked, 1):
            lines.append(
                f"{index}. <b>{html.escape(item['name'])}</b> — "
                f"{item['net']:+d} امتیاز | {item['wins']} برد | {item['losses']} باخت"
            )
    lines += ["", "<i>گزارش فقط داده‌های همین گروه و امتیازهای مجازی را نمایش می‌دهد.</i>"]
    return "\n".join(lines)

def _quick_bang_period_leaderboard_text(chat_id, period):
    labels = {"daily": "روزانه", "weekly": "هفتگی", "monthly": "ماهانه"}
    start = _quick_bang_period_start(period)
    with _db() as con:
        rows = con.execute("""SELECT details_json FROM mg_bang_quick_events
            WHERE chat_id=? AND created_at>=? ORDER BY event_id DESC""",
            (str(chat_id), start)).fetchall()
    totals = {}
    for row in rows:
        try:
            details = json.loads(row["details_json"] or "{}")
        except (TypeError, ValueError):
            continue
        for player in details.get("participants", []):
            uid = str(player.get("user_id", ""))
            if not uid:
                continue
            item = totals.setdefault(uid, {"name": str(player.get("name", "بازیکن")),
                                           "score": 0, "wins": 0, "losses": 0})
            item["name"] = str(player.get("name", item["name"]))
            delta = int(player.get("delta", 0))
            item["score"] += delta
            item["wins"] += int(delta > 0)
            item["losses"] += int(delta < 0)
    ranked = sorted(totals.values(), key=lambda item: (-item["score"], -item["wins"], item["name"]))[:10]
    lines = [f"🏆 <b>رتبه‌بندی {labels[period]} BANG | این گروه</b>",
             "━━━━━━━━━━━━━━━━━━━━"]
    if not ranked:
        lines.append("در این بازه هنوز شلیکی ثبت نشده است.")
    for index, item in enumerate(ranked, 1):
        medal = "🥇" if index == 1 else "🥈" if index == 2 else "🥉" if index == 3 else f"{index}."
        lines.append(f"{medal} <b>{html.escape(item['name'])}</b> — {item['score']:+d} امتیاز")
        lines.append(f"   برد: {item['wins']} | باخت: {item['losses']}")
    lines += ["", "<i>امتیازها از رویدادهای ثبت‌شده در همین بازه محاسبه شده‌اند.</i>"]
    return "\n".join(lines)


def _quick_bang_player_stats_text(chat_id, user_id):
    with _db() as con:
        rows = con.execute("""SELECT mode,created_at,details_json FROM mg_bang_quick_events
            WHERE chat_id=? ORDER BY event_id DESC""", (str(chat_id),)).fetchall()
    played = wins = losses = total = 0
    name = "بازیکن"
    latest = []
    for row in rows:
        try:
            details = json.loads(row["details_json"] or "{}")
        except (TypeError, ValueError):
            continue
        for player in details.get("participants", []):
            if str(player.get("user_id")) != str(user_id):
                continue
            played += 1
            name = str(player.get("name", name))
            delta = int(player.get("delta", 0))
            total += delta
            wins += int(delta > 0)
            losses += int(delta < 0)
            if len(latest) < 5:
                latest.append((row["mode"], delta, float(row["created_at"])))
    rate = (wins / played * 100) if played else 0
    lines = ["📊 <b>پرونده آماری BANG</b>", "━━━━━━━━━━━━━━━━━━━━",
             f"👤 بازیکن: <b>{html.escape(name)}</b>",
             f"🎮 تعداد حضور: <b>{played}</b>",
             f"🟢 برد: <b>{wins}</b> | 🔴 باخت: <b>{losses}</b>",
             f"📈 مجموع تغییر امتیاز: <b>{total:+d}</b>",
             f"🎯 نرخ برد: <b>{rate:.1f}%</b>",
             "━━━━━━━━━━━━━━━━━━━━", "🕘 <b>پنج رویداد اخیر</b>"]
    if not latest:
        lines.append("هنوز در شلیک سریعی شرکت نکرده‌ای.")
    for mode, delta, stamp in latest:
        label = "دوئل" if mode == "reply_duel" else "شلیک آزاد"
        lines.append(f"• {label} | {delta:+d} امتیاز | {time.strftime('%m/%d %H:%M', time.localtime(stamp))}")
    return "\n".join(lines)


def _quick_bang_player_record(chat_id, user_id):
    with _db() as con:
        rows = con.execute("""SELECT created_at,details_json FROM mg_bang_quick_events
            WHERE chat_id=? ORDER BY event_id ASC""", (str(chat_id),)).fetchall()
    events = []
    name = "بازیکن"
    for row in rows:
        try:
            details = json.loads(row["details_json"] or "{}")
        except (TypeError, ValueError):
            continue
        for player in details.get("participants", []):
            if str(player.get("user_id")) == str(user_id):
                delta = int(player.get("delta", 0))
                name = str(player.get("name", name))
                events.append((float(row["created_at"]), delta))
                break
    wins = sum(delta > 0 for _, delta in events)
    losses = sum(delta < 0 for _, delta in events)
    current_streak = best_win_streak = run = 0
    for _, delta in events:
        if delta > 0:
            run += 1
            best_win_streak = max(best_win_streak, run)
        else:
            run = 0
    for _, delta in reversed(events):
        if delta > 0:
            current_streak += 1
        else:
            break
    total = sum(delta for _, delta in events)
    badges = []
    if events:
        badges.append(("🌱", "شروع مسیر", "اولین حضور ثبت‌شده"))
    if len(events) >= 10:
        badges.append(("⚡", "بازیکن فعال", "۱۰ حضور یا بیشتر"))
    if len(events) >= 25:
        badges.append(("💠", "چهره باسابقه", "۲۵ حضور یا بیشتر"))
    if wins >= 5:
        badges.append(("🏅", "پنج پیروزی", "حداقل ۵ برد"))
    if best_win_streak >= 3:
        badges.append(("🔥", "روند سه‌تایی", "سه برد پیاپی در بهترین رکورد"))
    if total > 0:
        badges.append(("📈", "تراز مثبت", "مجموع امتیاز بالاتر از صفر"))
    return {"name": name, "played": len(events), "wins": wins, "losses": losses,
            "total": total, "current_streak": current_streak,
            "best_win_streak": best_win_streak, "badges": badges}


def _quick_bang_hall_text(chat_id):
    with _db() as con:
        rows = con.execute("""SELECT created_at,details_json FROM mg_bang_quick_events
            WHERE chat_id=? ORDER BY event_id ASC""", (str(chat_id),)).fetchall()
    players = {}
    for row in rows:
        try:
            details = json.loads(row["details_json"] or "{}")
        except (TypeError, ValueError):
            continue
        for item in details.get("participants", []):
            uid = str(item.get("user_id") or "")
            if not uid:
                continue
            player = players.setdefault(uid, {
                "name": str(item.get("name") or "بازیکن"), "played": 0,
                "wins": 0, "losses": 0, "total": 0, "streak": 0,
                "best_streak": 0, "last_seen": 0,
            })
            delta = int(item.get("delta", 0))
            player["name"] = str(item.get("name") or player["name"])
            player["played"] += 1
            player["wins"] += int(delta > 0)
            player["losses"] += int(delta < 0)
            player["total"] += delta
            player["streak"] = player["streak"] + 1 if delta > 0 else 0
            player["best_streak"] = max(player["best_streak"], player["streak"])
            player["last_seen"] = float(row["created_at"])
    if not players:
        return "🏛️ <b>تالار افتخارات BANG</b>\n━━━━━━━━━━━━━━━━━━━━\nهنوز رکوردی برای این گروه ثبت نشده است."
    def badge_count(p):
        return (int(p["played"] > 0) + int(p["played"] >= 10) +
                int(p["played"] >= 25) + int(p["wins"] >= 5) +
                int(p["best_streak"] >= 3) + int(p["total"] > 0))
    ranked = sorted(players.values(), key=lambda p: (
        badge_count(p), p["wins"], p["best_streak"], p["total"], p["played"]
    ), reverse=True)[:10]
    lines = ["🏛️ <b>تالار افتخارات BANG</b>",
             "━━━━━━━━━━━━━━━━━━━━",
             "رتبه‌بندی بر پایه نشان‌های فعال، بردها و رکورد پیاپی",
             "━━━━━━━━━━━━━━━━━━━━"]
    medals = ("🥇", "🥈", "🥉")
    for index, player in enumerate(ranked, 1):
        icon = medals[index - 1] if index <= 3 else f"{index}."
        lines.append(
            f"{icon} <b>{html.escape(player['name'])}</b> — "
            f"نشان: {badge_count(player)} | برد: {player['wins']} | "
            f"حضور: {player['played']} | تراز: {player['total']:+d} | "
            f"بهترین زنجیره: {player['best_streak']}"
        )
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append("امتیازها و رتبه‌ها صرفاً مجازی و مختص همین گروه‌اند.")
    return "\n".join(lines)


def _quick_bang_achievement_text(chat_id, user_id):
    record = _quick_bang_player_record(chat_id, user_id)
    lines = ["🏅 <b>افتخارات و رکوردهای BANG</b>",
             "━━━━━━━━━━━━━━━━━━━━",
             f"👤 بازیکن: <b>{html.escape(record['name'])}</b>",
             f"🎮 حضور: <b>{record['played']}</b> | برد: <b>{record['wins']}</b> | باخت: <b>{record['losses']}</b>",
             f"🔥 بردهای پیاپی فعلی: <b>{record['current_streak']}</b>",
             f"🏆 بهترین زنجیره برد: <b>{record['best_win_streak']}</b>",
             f"📊 تراز امتیاز: <b>{record['total']:+d}</b>",
             "━━━━━━━━━━━━━━━━━━━━", "🎖️ <b>نشان‌های فعال‌شده</b>"]
    if not record["badges"]:
        lines.append("هنوز نشانی فعال نشده؛ با شرکت در بازی نشان‌های جدید باز می‌شوند.")
    else:
        for icon, title, requirement in record["badges"]:
            lines.append(f"{icon} <b>{title}</b> — {requirement}")
    return "\n".join(lines)


def handle_message(bot, message):
    chat = message.get("chat") or {}
    text = (message.get("text") or "").strip().casefold()
    if chat.get("type") not in ("group", "supergroup"):
        return False
    # Short Persian triggers are intentionally exact-match (with punctuation
    # tolerance) so ordinary conversation is never mistaken for a game action.
    quick_trigger = text.strip(" \\t\\r\\n.!؟،,؛;:!?").replace("ي", "ی").replace("ك", "ک")
    if quick_trigger in {"بنگ", "bang", "/bang", "شلیک", "شلیک کن", "شلیک سریع",
                         "پخ", "پَخ", "پخ کن", "پَخ کن"} or text.startswith("/bang@"):
        return _quick_bang(bot, message)
    if text in {"شروع بنگ", "ساخت اتاق بنگ"}:
        return create_room(bot, message)
    if text.startswith("انتقال بنگ "):
        return _transfer_bang_xp(bot, message, text)
    if text in {"تورنمنت بنگ", "ساخت تورنمنت بنگ", "مسابقات حذفی بنگ"}:
        return create_tournament(bot, message)
    if text in {"وضعیت تورنمنت بنگ", "جدول تورنمنت بنگ"}:
        tournament = _tournament_active(chat.get("id"))
        if tournament:
            _send(bot, chat.get("id"), _tournament_text(tournament), _tournament_keyboard(tournament))
        else:
            _send(bot, chat.get("id"), "در این گروه تورنمنت فعالی وجود ندارد.")
        return True
    if text in {"راهنمای بنگ", "راهنما بنگ"}:
        _send(bot, chat.get("id"), "💠 راهنمای کامل MASIH BANG\n\nشلیک سریع:\n• «بنگ» بدون ریپلای: چهار عضو شناخته‌شده و فعال همین گروه به‌صورت تصادفی انتخاب می‌شوند؛ دو نفر ۲ امتیاز مجازی می‌گیرند و دو نفر ۲ امتیاز از دست می‌دهند.\n• «بنگ» در پاسخ به پیام یک عضو: دوئل فقط بین فرستنده و همان عضو انجام می‌شود.\n• هر کاربر در همه گروه‌ها هر ۵ دقیقه یک‌بار می‌تواند شلیک کند. اگر چهار عضو شناخته‌شده نباشند، شلیک آزاد انجام نمی‌شود و زمان انتظار مصرف نمی‌شود.\n\nرتبه، گزارش و پروفایل:\n• «رتبه سریع بنگ»، «رتبه روزانه بنگ»، «رتبه هفتگی بنگ»، «رتبه ماهانه بنگ»\n• «گزارش روزانه بنگ» و «گزارش هفتگی بنگ»\n• «آمار شلیک من»، «افتخارات شلیک من»، «تاریخچه بنگ من»\n• «تاریخچه بنگ گروه»، «تالار افتخارات بنگ»\n• با ریپلای به پیام عضو و ارسال «آمار شلیک» یا «افتخارات شلیک»، پرونده همان عضو نمایش داده می‌شود.\n\nمیدان مسابقه و امکانات تیمی:\n• «شروع بنگ» برای ساخت اتاق؛ حداقل ۳ و حداکثر ۶ بازیکن.\n• «تورنمنت بنگ» برای ساخت جدول حذفی؛ حداقل ۴ شرکت‌کننده.\n• «وضعیت تورنمنت بنگ»، «تاریخچه تورنمنت بنگ»، «لیگ بنگ»، «لیگ تیمی بنگ»\n• «ماموریت بنگ»، «دریافت پاداش بنگ»، «دستاورد بنگ»، «آمار بنگ»\n• «کلن بنگ»، «ساخت کلن بنگ نام»، «عضویت کلن بنگ نام»، «خروج از کلن بنگ»\n\nتمام امتیازها و پاداش‌ها مجازی‌اند و امتیاز شلیک سریع در هر گروه جداگانه محاسبه می‌شود.")
        return True
    if text in {"لیگ بنگ", "فصل بنگ", "رتبه فصل بنگ"}:
        _send(bot, chat.get("id"), _season_leaderboard_text())
        return True
    if text in {"لیگ تیمی بنگ", "رتبه کلن‌های بنگ", "فصل تیمی بنگ"}:
        _send(bot, chat.get("id"), _clan_season_leaderboard_text())
        return True
    if text in {"تاریخچه تورنمنت بنگ", "تورنمنت‌های قبلی بنگ"}:
        _send(bot, chat.get("id"), _tournament_history_text(chat.get("id")))
        return True
    if text in {"رتبه بنگ", "رنک بنگ", "جدول بنگ"}:
        _send(bot, chat.get("id"), _leaderboard_text())
        return True
    if text in {"گزارش هفتگی بنگ", "گزارش هفته بنگ", "عملکرد هفتگی بنگ"}:
        _send(bot, chat.get("id"), _quick_bang_weekly_report_text(chat.get("id")))
        return True
    if text in {"گزارش روزانه بنگ", "گزارش امروز بنگ", "عملکرد روزانه بنگ"}:
        _send(bot, chat.get("id"), _quick_bang_daily_report_text(chat.get("id")))
        return True
    if text in {"رتبه سریع بنگ", "جدول امتیاز بنگ", "رتبه شلیک بنگ"}:
        _send(bot, chat.get("id"), _quick_bang_leaderboard_text(chat.get("id")))
        return True
    if text in {"رتبه روزانه بنگ", "جدول روزانه بنگ"}:
        _send(bot, chat.get("id"), _quick_bang_period_leaderboard_text(chat.get("id"), "daily"))
        return True
    if text in {"رتبه هفتگی بنگ", "جدول هفتگی بنگ"}:
        _send(bot, chat.get("id"), _quick_bang_period_leaderboard_text(chat.get("id"), "weekly"))
        return True
    if text in {"رتبه ماهانه بنگ", "جدول ماهانه بنگ"}:
        _send(bot, chat.get("id"), _quick_bang_period_leaderboard_text(chat.get("id"), "monthly"))
        return True
    if text in {"آمار شلیک", "پروفایل شلیک", "آمار بازیکن بنگ"}:
        reply = message.get("reply_to_message") or message.get("reply_to") or {}
        target = reply.get("from") or reply.get("from_user") or reply.get("sender") or {}
        target_id = target.get("id")
        if not target_id or target.get("is_bot"):
            _send(bot, chat.get("id"), "برای مشاهده پرونده، دستور «آمار شلیک» را در پاسخ به پیام یک عضو بفرست.")
        else:
            _send(bot, chat.get("id"), _quick_bang_player_stats_text(chat.get("id"), target_id))
        return True
    if text in {"افتخارات شلیک", "نشان‌های بازیکن بنگ"}:
        reply = message.get("reply_to_message") or message.get("reply_to") or {}
        target = reply.get("from") or reply.get("from_user") or reply.get("sender") or {}
        target_id = target.get("id")
        if not target_id or target.get("is_bot"):
            _send(bot, chat.get("id"), "برای مشاهده نشان‌ها، دستور «افتخارات شلیک» را در پاسخ به پیام یک عضو بفرست.")
        else:
            _send(bot, chat.get("id"), _quick_bang_achievement_text(chat.get("id"), target_id))
        return True
    if text in {"آمار شلیک من", "پروفایل شلیک من"}:
        _send(bot, chat.get("id"), _quick_bang_player_stats_text(chat.get("id"), (message.get("from") or {}).get("id")))
        return True
    if text in {"افتخارات شلیک من", "نشان‌های بنگ من", "رکورد شلیک من"}:
        _send(bot, chat.get("id"), _quick_bang_achievement_text(chat.get("id"), (message.get("from") or {}).get("id")))
        return True
    if text in {"تالار افتخارات بنگ", "رتبه افتخارات بنگ", "قهرمانان بنگ"}:
        _send(bot, chat.get("id"), _quick_bang_hall_text(chat.get("id")))
        return True
    if text in {"تاریخچه شلیک بنگ", "تاریخچه بنگ گروه"}:
        _send(bot, chat.get("id"), _quick_bang_history_text(chat.get("id")))
        return True
    if text in {"تاریخچه شلیک من", "تاریخچه بنگ من"}:
        _send(bot, chat.get("id"), _quick_bang_history_text(chat.get("id"), (message.get("from") or {}).get("id")))
        return True
    if text in {"وضعیت بنگ", "اتاق بنگ"}:
        room = _active(chat.get("id"))
        if not room:
            _send(bot, chat.get("id"), "در این گروه اتاق BANG فعالی وجود ندارد.")
        else:
            _send(bot, chat.get("id"), _room_text(room), _keyboard(room))
        return True
    uid = str((message.get("from") or {}).get("id", ""))
    if text in {"ماموریت بنگ", "ماموریت‌های بنگ"}:
        _send(bot, chat.get("id"), _daily_text(uid))
        return True
    if text in {"دریافت پاداش بنگ", "جایزه روزانه بنگ"}:
        ok = _claim_daily(uid)
        _send(bot, chat.get("id"), "🎁 ۳۰ XP به پروفایل اضافه شد." if ok else "هنوز همه مأموریت‌ها کامل نشده‌اند یا پاداش امروز را قبلاً گرفته‌ای.")
        return True
    if text in {"دستاورد بنگ", "افتخارات بنگ"}:
        _send(bot, chat.get("id"), _achievement_text(uid))
        return True
    if text in {"کلن بنگ", "کلن‌های بنگ"}:
        _send(bot, chat.get("id"), _clan_text(uid))
        return True
    if text.startswith("ساخت کلن بنگ "):
        ok, result = _create_clan(uid, text[len("ساخت کلن بنگ "):])
        _send(bot, chat.get("id"), ("✅ " if ok else "⚠️ ") + result)
        return True
    if text.startswith("عضویت کلن بنگ "):
        ok, result = _join_clan(uid, text[len("عضویت کلن بنگ "):])
        _send(bot, chat.get("id"), ("✅ " if ok else "⚠️ ") + result)
        return True
    if text in {"تاریخچه بنگ", "مسابقات من"}:
        _send(bot, chat.get("id"), _history_text(uid))
        return True
    if text in {"خروج از کلن بنگ", "ترک کلن بنگ"}:
        ok, result = _leave_clan(uid)
        _send(bot, chat.get("id"), ("✅ " if ok else "⚠️ ") + result)
        return True
    if text in {"آمار بنگ", "پروفایل بنگ"}:
        _send(bot, chat.get("id"), _profile_text(uid))
        return True
    return False


def _advance_turn(room, current_id):
    living = _living(room)
    if len(living) <= 1:
        _finish(room, living[0]["id"] if living else None)
        return
    current_index = next((i for i, p in enumerate(living) if str(p["id"]) == str(current_id)), -1)
    room["data"]["turn"] = (current_index + 1) % len(living)
    if room["data"]["turn"] == 0:
        room["data"]["round"] = int(room["data"].get("round", 1)) + 1


def handle_callback(bot, callback):
    data = str(callback.get("data") or "")
    parts = data.split(":")
    if not parts or parts[0] != "bang":
        return False
    uid = str((callback.get("from") or {}).get("id", ""))
    if len(parts) < 2:
        _answer(bot, callback, "درخواست نامعتبر")
        return True
    action = parts[1]
    if action == "tourney":
        if len(parts) < 4:
            _answer(bot, callback, "شناسه تورنمنت نامعتبر است")
            return True
        subaction, tournament_id = parts[2], parts[3]
        tournament = _tournament_get(tournament_id)
        if not tournament:
            _answer(bot, callback, "این تورنمنت دیگر وجود ندارد")
            return True
        callback_chat = (callback.get("message") or {}).get("chat") or {}
        if callback_chat.get("id") is not None and str(callback_chat.get("id")) != str(tournament["chat_id"]):
            _answer(bot, callback, "این دکمه متعلق به گروه دیگری است")
            return True
        if subaction == "refresh":
            _send(bot, tournament["chat_id"], _tournament_text(tournament), _tournament_keyboard(tournament))
            _answer(bot, callback, "جدول به‌روزرسانی شد")
            return True
        if subaction == "join":
            if tournament["status"] != "registration":
                _answer(bot, callback, "ثبت‌نام این تورنمنت بسته شده است")
                return True
            if any(str(p["id"]) == uid for p in tournament["data"]["players"]):
                _answer(bot, callback, "قبلاً ثبت‌نام کرده‌ای")
                return True
            if len(tournament["data"]["players"]) >= 16:
                _answer(bot, callback, "ظرفیت ۱۶ نفر تکمیل شده است")
                return True
            user = callback.get("from") or {}
            tournament["data"]["players"].append({"id": uid,
                "name": str(user.get("first_name") or user.get("username") or "بازیکن")[:48]})
            _tournament_save(tournament)
            _send(bot, tournament["chat_id"], _tournament_text(tournament), _tournament_keyboard(tournament))
            _answer(bot, callback, "ثبت‌نام تورنمنت انجام شد")
            return True
        if subaction == "start":
            if uid != str(tournament["host_id"]):
                _answer(bot, callback, "فقط سازنده تورنمنت می‌تواند ثبت‌نام را ببندد")
                return True
            if tournament["status"] != "registration":
                _answer(bot, callback, "این تورنمنت قبلاً شروع شده یا بسته شده است")
                return True
            players = list(tournament["data"]["players"])
            if len(players) < 4:
                _answer(bot, callback, "برای شروع تورنمنت حداقل ۴ شرکت‌کننده لازم است")
                return True
            random.shuffle(players)
            size = 1
            while size < len(players):
                size *= 2
            players += [None] * (size - len(players))
            first_round = []
            for index in range(0, size, 2):
                p1, p2 = players[index], players[index + 1]
                first_round.append({"match_no": len(first_round) + 1, "p1": p1, "p2": p2,
                    "winner": p1 if p2 is None else None,
                    "status": "complete" if p2 is None else "pending", "room_id": None})
            tournament["data"]["players"] = [p for p in tournament["data"]["players"]]
            tournament["data"]["rounds"] = [first_round]
            tournament["status"] = "running"
            _tournament_save(tournament)
            _advance_tournament(bot, tournament)
            _send(bot, tournament["chat_id"], _tournament_text(tournament))
            _answer(bot, callback, "جدول حذفی ساخته شد")
            return True
        _answer(bot, callback, "عملیات تورنمنت ناشناخته است")
        return True
    if action == "open":
        source = callback.get("message") or {}
        synthetic = {"chat": source.get("chat") or {}, "from": callback.get("from") or {}}
        create_room(bot, synthetic)
        _answer(bot, callback, "اتاق BANG آماده شد")
        return True
    if action == "leaderboard":
        _send(bot, (callback.get("message") or {}).get("chat", {}).get("id"), _leaderboard_text())
        _answer(bot, callback, "رتبه‌بندی آماده شد")
        return True
    if len(parts) < 3:
        _answer(bot, callback, "شناسه اتاق نامعتبر")
        return True
    room = _get(parts[2])
    if not room:
        _answer(bot, callback, "این اتاق دیگر وجود ندارد")
        return True
    callback_chat = (callback.get("message") or {}).get("chat") or {}
    if callback_chat.get("id") is not None and str(callback_chat.get("id")) != str(room["chat_id"]):
        _answer(bot, callback, "این دکمه متعلق به گفت‌وگوی دیگری است")
        return True
    d = room["data"]
    if not isinstance(d, dict) or not isinstance(d.get("players"), list):
        _answer(bot, callback, "اطلاعات اتاق ناسالم است؛ میزبان باید اتاق تازه‌ای بسازد")
        return True
    player = next((p for p in d["players"] if str(p["id"]) == uid), None)
    if action == "rematch":
        if room["state"] != "finished":
            _answer(bot, callback, "بازی دوباره فقط پس از پایان مسابقه فعال می‌شود")
            return True
        if uid != str(room["host_id"]):
            _answer(bot, callback, "فقط میزبان می‌تواند مسابقه دوباره بسازد")
            return True
        if _active(room["chat_id"]):
            _answer(bot, callback, "در این گروه یک اتاق فعال دیگر وجود دارد")
            return True
        old_players = room["data"].get("players", [])
        if not any(str(p.get("id")) == uid for p in old_players):
            _answer(bot, callback, "میزبان در فهرست مسابقه قبلی نیست")
            return True
        rid = uuid.uuid4().hex[:8]
        new_room = {
            "room_id": rid, "chat_id": room["chat_id"], "host_id": uid,
            "state": "lobby", "created_at": time.time(),
            "data": {"players": [
                {"id": str(p["id"]), "name": str(p.get("name", "بازیکن"))[:48],
                 "hp": 100, "shield": 0, "energy": 3, "wins": 0}
                for p in old_players[:MAX_PLAYERS]
            ], "turn": 0, "round": 1, "last_target": "", "history": []}
        }
        _save(new_room)
        _publish(bot, new_room)
        _answer(bot, callback, "اتاق مسابقه دوباره ساخته شد")
        return True
    if action == "refresh":
        _publish(bot, room)
        _answer(bot, callback, "وضعیت به‌روز شد")
        return True
    if action == "join":
        if room["state"] != "lobby":
            _answer(bot, callback, "ثبت‌نام این مسابقه بسته شده")
            return True
        if player:
            _answer(bot, callback, "قبلاً وارد اتاق شده‌ای")
            return True
        if len(d["players"]) >= MAX_PLAYERS:
            _answer(bot, callback, "ظرفیت اتاق تکمیل است")
            return True
        msg = callback.get("from") or {}
        name = msg.get("first_name") or msg.get("username") or "بازیکن"
        d["players"].append({"id": uid, "name": name[:48], "hp": 100, "shield": 0, "energy": 3, "wins": 0})
    elif action == "leave":
        if room["state"] != "lobby" or not player:
            _answer(bot, callback, "خروج از این اتاق ممکن نیست")
            return True
        if uid == str(room["host_id"]):
            room["state"] = "cancelled"
            _save(room)
            _send(bot, room["chat_id"], "اتاق BANG توسط میزبان لغو شد.")
            _answer(bot, callback, "اتاق لغو شد")
            return True
        d["players"] = [p for p in d["players"] if str(p["id"]) != uid]
    elif action == "start":
        if uid != str(room["host_id"]):
            _answer(bot, callback, "فقط میزبان می‌تواند مسابقه را آغاز کند")
            return True
        if room["state"] != "lobby" or len(d["players"]) < MIN_PLAYERS:
            _answer(bot, callback, "برای شروع حداقل سه بازیکن لازم است")
            return True
        random.shuffle(d["players"])
        d["turn"] = 0
        d["round"] = 1
        room["state"] = "active"
    elif action == "act":
        if room["state"] != "active" or not player:
            _answer(bot, callback, "این حرکت در دسترس نیست")
            return True
        current = _turn_player(room)
        if not current or str(current["id"]) != uid:
            _answer(bot, callback, "هنوز نوبت تو نیست")
            return True
        move = parts[3] if len(parts) > 3 else ""
        if move == "shield":
            if player["energy"] < 1 or player["shield"] >= MAX_SHIELD:
                _answer(bot, callback, "انرژی یا ظرفیت سپر کافی نیست")
                return True
            player["energy"] -= 1
            player["shield"] = min(MAX_SHIELD, player["shield"] + 30)
            d["history"].append(f"{player['name']} سپر انرژی را تقویت کرد")
            d["history"] = d["history"][-100:]
        elif move == "charge":
            if player["energy"] >= MAX_ENERGY:
                _answer(bot, callback, "انرژی کامل است")
                return True
            player["energy"] = min(MAX_ENERGY, player["energy"] + 2)
            d["history"].append(f"{player['name']} انرژی را بازیابی کرد")
            d["history"] = d["history"][-100:]
        elif move == "repair":
            if player.get("repair_used"):
                _answer(bot, callback, "ترمیم اضطراری فقط یک بار در هر مسابقه قابل استفاده است")
                return True
            if player["energy"] < 3 or player["hp"] >= 100:
                _answer(bot, callback, "برای ترمیم به ۳ انرژی و مقداری آسیب نیاز داری")
                return True
            player["energy"] -= 3
            player["hp"] = min(100, player["hp"] + 30)
            player["repair_used"] = True
            d["history"].append(f"{player['name']} ترمیم اضطراری انجام داد")
            d["history"] = d["history"][-100:]
        elif move == "pulse":
            _answer(bot, callback, "ابتدا هدف را از دکمه‌های هدف انتخاب کن")
            return True
        else:
            _answer(bot, callback, "حرکت ناشناخته")
            return True
        _record_daily_action(uid, move)
        _advance_turn(room, uid)
    elif action == "target":
        if room["state"] != "active" or not player:
            _answer(bot, callback, "مسابقه فعال نیست")
            return True
        current = _turn_player(room)
        if not current or str(current["id"]) != uid:
            _answer(bot, callback, "هنوز نوبت تو نیست")
            return True
        target_id = parts[3] if len(parts) > 3 else ""
        target = next((p for p in _living(room) if str(p["id"]) == target_id and str(p["id"]) != uid), None)
        if not target:
            _answer(bot, callback, "هدف معتبر نیست")
            return True
        mode = parts[4] if len(parts) > 4 else "pulse"
        if mode == "overload":
            if player.get("overload_used"):
                _answer(bot, callback, "اورلود فقط یک بار در هر مسابقه قابل استفاده است")
                return True
            if player["energy"] < 3:
                _answer(bot, callback, "برای اورلود به سه واحد انرژی نیاز داری")
                return True
            player["energy"] -= 3
            bypass = min(target["shield"], 15)
            target["shield"] -= bypass
            absorbed = min(target["shield"], 25)
            target["shield"] -= absorbed
            damage = 40 - absorbed
            player["overload_used"] = True
            move_label = "اورلود"
        elif mode == "pulse":
            if player["energy"] < 2:
                _answer(bot, callback, "برای پالس انرژی به دو واحد انرژی نیاز داری")
                return True
            player["energy"] -= 2
            absorbed = min(target["shield"], 25)
            target["shield"] -= absorbed
            damage = 25 - absorbed
            move_label = "پالس"
        else:
            _answer(bot, callback, "نوع حرکت معتبر نیست")
            return True
        target["hp"] = max(0, target["hp"] - damage)
        d["history"].append(f"{player['name']} {move_label} انرژی را به {target['name']} فرستاد")
        d["history"] = d["history"][-100:]
        _record_daily_action(uid, "pulse")
        _advance_turn(room, uid)
    else:
        _answer(bot, callback, "عملیات ناشناخته")
        return True
    _save(room)
    _publish(bot, room)
    if room["state"] == "finished":
        _send(bot, room["chat_id"], "🏆 مسابقه تمام شد؛ نتیجه در پروفایل بازیکنان ثبت شد.")
    _answer(bot, callback, "حرکت ثبت شد")
    return True
