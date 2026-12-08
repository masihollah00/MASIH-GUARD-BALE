"""Persistent, native-chat Mafia game engine for Bale.

All eliminations are abstract game events. Secret roles and night actions are
sent only to the player's private chat. No Web App or Mini App is used.
"""
import json
import logging
import random
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from config import DB_PATH, OWNER_ID, OWNER_USERNAME
from database import access_status, is_bot_admin
from moderation_service import is_group_admin

log = logging.getLogger("masih-mafia")

PHASE_SECONDS = {"night": 100, "day": 150, "vote": 45}
ROLE_NAMES = {
    "mafia": "مافیا",
    "doctor": "پزشک",
    "detective": "کارآگاه",
    "villager": "شهروند",
}
ROLE_GUIDES = {
    "mafia": "شب‌ها با هم‌تیمی‌هایت هماهنگ شو و با انتخاب محرمانه، یک نفر را از بازی خارج کنید. هویتت را فاش نکن.",
    "doctor": "هر شب یک نفر را برای محافظت انتخاب کن. می‌توانی خودت را هم نجات بدهی.",
    "detective": "هر شب یک بازیکن را بررسی کن؛ ربات نتیجه را فقط به خودت می‌گوید.",
    "villager": "با گفت‌وگو و استدلال، مافیا را پیدا کن و در رأی‌گیری شرکت کن.",
}


def _db():
    con = sqlite3.connect(str(DB_PATH), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init_mafia_db():
    with _db() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS mafia_rooms(
            room_id TEXT PRIMARY KEY,
            chat_id TEXT NOT NULL,
            creator_id TEXT NOT NULL,
            capacity INTEGER NOT NULL,
            state TEXT NOT NULL,
            phase TEXT NOT NULL,
            round_no INTEGER NOT NULL DEFAULT 0,
            players_json TEXT NOT NULL,
            roles_json TEXT NOT NULL DEFAULT '{}',
            alive_json TEXT NOT NULL DEFAULT '[]',
            votes_json TEXT NOT NULL DEFAULT '{}',
            actions_json TEXT NOT NULL DEFAULT '{}',
            deadline REAL NOT NULL DEFAULT 0,
            message_id TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """)
        columns = {row[1] for row in con.execute("PRAGMA table_info(mafia_rooms)").fetchall()}
        if "meta_json" not in columns:
            con.execute("ALTER TABLE mafia_rooms ADD COLUMN meta_json TEXT NOT NULL DEFAULT '{}'")
        con.execute("CREATE INDEX IF NOT EXISTS idx_mafia_chat_state ON mafia_rooms(chat_id,state)")


def _load(row):
    if not row:
        return None
    d = dict(row)
    for field in ("players", "roles", "alive", "votes", "actions"):
        d[field] = json.loads(d.pop(field + "_json"))
    d["meta"] = json.loads(d.get("meta_json") or "{}")
    d.pop("meta_json", None)
    return d


def _save(room):
    now = datetime.now(timezone.utc).isoformat()
    room["updated_at"] = now
    with _db() as con:
        con.execute("""
        UPDATE mafia_rooms SET state=?,phase=?,round_no=?,players_json=?,roles_json=?,
        alive_json=?,votes_json=?,actions_json=?,deadline=?,message_id=?,meta_json=?,updated_at=?
        WHERE room_id=?
        """, (
            room["state"], room["phase"], room["round_no"],
            json.dumps(room["players"], ensure_ascii=False),
            json.dumps(room["roles"], ensure_ascii=False),
            json.dumps(room["alive"], ensure_ascii=False),
            json.dumps(room["votes"], ensure_ascii=False),
            json.dumps(room["actions"], ensure_ascii=False),
            room["deadline"], str(room.get("message_id", "")),
            json.dumps(room.get("meta", {}), ensure_ascii=False), now, room["room_id"],
        ))


def _get(room_id):
    with _db() as con:
        row = con.execute("SELECT * FROM mafia_rooms WHERE room_id=?", (room_id,)).fetchone()
    return _load(row)


def _active_for_chat(chat_id):
    # This lookup is also used by other game engines before the main startup
    # initializer runs (for example in isolated tests and recovery paths).
    # Ensure the schema exists so a fresh database never breaks game routing.
    init_mafia_db()
    with _db() as con:
        row = con.execute(
            "SELECT * FROM mafia_rooms WHERE chat_id=? AND state IN ('choosing','lobby','waiting_private','playing') ORDER BY created_at DESC LIMIT 1",
            (str(chat_id),),
        ).fetchone()
    return _load(row)


def _button(text, data):
    return {"text": text, "callback_data": data}


def _can_manage_mafia(bot, chat_id, actor):
    uid = str((actor or {}).get("id", ""))
    username = str((actor or {}).get("username") or (actor or {}).get("user_name") or "").lstrip("@").casefold()
    if (OWNER_ID and uid == str(OWNER_ID)) or (OWNER_USERNAME and username == OWNER_USERNAME):
        return True
    if uid and is_bot_admin(uid):
        return True
    return is_group_admin(bot, chat_id, uid) is True


def _keyboard(rows):
    return {"inline_keyboard": rows}


def _mention(player):
    name = player.get("name") or "بازیکن"
    return name.replace("<", "").replace(">", "")[:50]


def _player(room, uid):
    return next((p for p in room["players"] if str(p["id"]) == str(uid)), None)


def _living(room):
    return [p for p in room["players"] if str(p["id"]) in set(map(str, room["alive"]))]


def _send(bot, chat_id, text, rows=None):
    kwargs = {"parse_mode": "HTML"}
    if rows:
        kwargs["reply_markup"] = _keyboard(rows)
    return bot.send_message(chat_id, text, **kwargs)


def _photo(bot, chat_id, stage, caption, rows=None):
    """Send an original locally generated stage illustration with the caption."""
    try:
        from mafia_art import make_stage_art
        path = make_stage_art(stage)
        kwargs = {"parse_mode": "HTML"}
        if rows:
            kwargs["reply_markup"] = _keyboard(rows)
        return bot.send_photo(chat_id, path, caption=caption, **kwargs)
    except Exception:
        log.exception("Mafia stage illustration failed; falling back to text")
        return _send(bot, chat_id, caption, rows)


def create_lobby(bot, chat_id, creator, name=""):
    existing = _active_for_chat(chat_id)
    if existing:
        _send(bot, chat_id, "⚠️ در این گروه یک اتاق مافیا در مرحله ثبت‌نام یا اجرا قرار دارد. ابتدا همان بازی را به پایان برسانید.")
        return
    from games import _active as base_active
    from extended_games import _active as extended_active
    from advanced_board_games import _active as board_active
    from battleship_game import _active as battleship_active
    from chess_game import _active as chess_active
    if base_active(chat_id) or extended_active(chat_id) or board_active(chat_id) or battleship_active(chat_id) or chess_active(chat_id):
        _send(bot, chat_id, "⚠️ ابتدا بازی فعال گروه را تمام کنید؛ هم‌زمان فقط یک بازی اصلی اجرا می‌شود.")
        return
    try:
        _send(bot, creator, "🕵️ برای دریافت نقش محرمانه و مدیریت بازی، پیوی ربات فعال شد. حالا به گروه برگرد.")
    except Exception:
        _send(bot, chat_id, "برای ساخت اتاق مافیا، ابتدا گفت‌وگوی خصوصی ربات را با فرمان «شروع» فعال کنید؛ سپس از داخل گروه دوباره فرمان «مافیا» را اجرا کنید.")
        return
    room_id = uuid.uuid4().hex[:8].upper()
    now = datetime.now(timezone.utc).isoformat()
    with _db() as con:
        con.execute("""
        INSERT INTO mafia_rooms(room_id,chat_id,creator_id,capacity,state,phase,
        players_json,created_at,updated_at)
        VALUES(?,?,?,?,?,?,?,?,?)
        """, (room_id, str(chat_id), str(creator), 0, "choosing", "lobby",
              json.dumps([{"id": str(creator), "name": name or "سازنده اتاق"}], ensure_ascii=False), now, now))
    sent = _send(bot, chat_id,
          "🌃 <b>اتاق مافیای MASIH GUARD</b>\n━━━━━━━━━━━━━━━━━━\n"
          "ظرفیت میز را انتخاب کن. پس از انتخاب، بازیکنان با دکمه ثبت‌نام می‌کنند.",
          [[_button("۶ نفره", f"mf:size:{room_id}:6"),
            _button("۸ نفره", f"mf:size:{room_id}:8"),
            _button("۱۰ نفره", f"mf:size:{room_id}:10")],
           [_button("لغو اتاق", f"mf:cancel:{room_id}")]])
    if isinstance(sent, dict) and sent.get("message_id") is not None:
        room = _get(room_id)
        if room:
            room["message_id"] = str(sent["message_id"])
            _save(room)


def _lobby_text(room):
    names = "\n".join(
        f"{i}. {_mention(p)}" for i, p in enumerate(room["players"], 1)
    ) or "هنوز بازیکنی به این اتاق نپیوسته است."
    return (
        "🕵️ <b>اتاق مافیای آنلاین | مرحله ثبت‌نام</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 اتاق: <code>{room['room_id']}</code>\n"
        f"👥 ظرفیت: <b>{len(room['players'])}/{room['capacity']}</b>\n"
        f"🟢 وضعیت: {'تکمیل شد' if len(room['players']) == room['capacity'] else 'در انتظار بازیکن'}\n\n"
        f"{names}\n\n"
        "برای پیوستن، دکمه «شرکت در بازی» را انتخاب کنید. برای دریافت نقش و پیام‌های محرمانه، لازم است پیش‌تر گفت‌وگوی خصوصی ربات را با فرمان «شروع» فعال کرده باشید."
    )


def _lobby_update(bot, room, message_id=None):
    """Update the single registration message so the player list stays at the top."""
    if message_id is not None:
        room["message_id"] = str(message_id)
    rows = []
    if len(room["players"]) < room["capacity"]:
        rows.append([_button("🎭 شرکت در بازی", f"mf:join:{room['room_id']}")])
    rows.append([_button("🚪 خروج از اتاق", f"mf:leave:{room['room_id']}")])
    rows.append([_button("🔄 تازه‌سازی", f"mf:refresh:{room['room_id']}")])
    message_id = room.get("message_id")
    if message_id:
        try:
            bot.edit_message_text(
                room["chat_id"], message_id, _lobby_text(room),
                parse_mode="HTML", reply_markup=_keyboard(rows),
            )
            _save(room)
            return
        except Exception:
            log.exception("Could not edit Mafia lobby message; sending a replacement")
    sent = _send(bot, room["chat_id"], _lobby_text(room), rows)
    if isinstance(sent, dict) and sent.get("message_id") is not None:
        room["message_id"] = str(sent["message_id"])
    _save(room)


def _role_deal(room):
    n = room["capacity"]
    mafia_count = 1 if n == 6 else (2 if n == 8 else 3)
    roles = ["mafia"] * mafia_count + ["doctor", "detective"]
    roles += ["villager"] * (n - len(roles))
    random.SystemRandom().shuffle(roles)
    return {str(p["id"]): role for p, role in zip(room["players"], roles)}


def _lock_group(bot, room):
    """Lock default member chat permissions, then selectively allow game players.

    Original group and participant permissions are persisted for restoration.
    If Bale does not expose the required methods/permissions, the game is not
    started and the group is left untouched.
    """
    try:
        chat = bot.get_chat(room["chat_id"])
        original = chat.get("permissions") if isinstance(chat, dict) else None
        if not isinstance(original, dict) or not original:
            raise RuntimeError("Bale did not return the group's original permissions")
        member_permissions = {}
        for player in room["players"]:
            member = bot.get_chat_member(room["chat_id"], player["id"])
            if not isinstance(member, dict):
                raise RuntimeError("Could not read a player's current permissions")
            if member.get("status") in ("administrator", "creator", "owner"):
                # Group admins are exempt from default restrictions in Bale.
                member_permissions[str(player["id"])] = {"_admin": True}
                continue
            saved = {
                key: bool(value) for key, value in member.items()
                if key.startswith("can_")
            }
            if not saved or "can_send_messages" not in saved:
                raise RuntimeError("Bale did not return restorable member permissions")
            member_permissions[str(player["id"])] = saved
        room["meta"]["original_group_permissions"] = original
        room["meta"]["original_member_permissions"] = member_permissions
        _save(room)
        locked = {
            "can_send_messages": False,
            "can_send_media_messages": False,
            "can_send_other_messages": False,
            "can_add_web_page_previews": False,
        }
        bot.set_chat_permissions(room["chat_id"], locked)
        allowed = {
            "can_send_messages": True,
            "can_send_media_messages": True,
            "can_send_other_messages": True,
            "can_add_web_page_previews": True,
        }
        for player in room["players"]:
            if not member_permissions.get(str(player["id"]), {}).get("_admin"):
                bot.restrict_chat_member(room["chat_id"], player["id"], allowed)
        room["meta"]["group_locked"] = True
        _save(room)
        return True
    except Exception as exc:
        log.exception("Could not safely lock Mafia group")
        try:
            original = room.get("meta", {}).get("original_group_permissions")
            if original:
                bot.set_chat_permissions(room["chat_id"], original)
            for uid, perms in room.get("meta", {}).get("original_member_permissions", {}).items():
                if perms and not perms.get("_admin"):
                    bot.restrict_chat_member(room["chat_id"], uid, perms)
        except Exception:
            log.exception("Failed to roll back partial Mafia group lock")
            _send(bot, room["chat_id"],
                  "🚨 هشدار مهم: بازگردانی خودکار مجوزهای گروه پس از خطای قفل کامل نشد. "
                  "مدیر گروه باید همین حالا دسترسی‌های ارسال پیام را بررسی و در صورت نیاز دستی بازگرداند.")
        _send(bot, room["chat_id"],
              "⛔ بازی شروع نشد؛ قفل امن گروه از طریق API بله تأیید نشد یا مجوز مدیر کافی نیست. "
              "هیچ ادعایی درباره قفل‌شدن گروه نداریم. جزئیات خطا در گزارش ربات ثبت شد.")
        return False


def _restore_group(bot, room):
    meta = room.get("meta", {})
    if not meta.get("group_locked"):
        return
    try:
        original = meta.get("original_group_permissions")
        if not original:
            raise RuntimeError("Original group permissions missing; refusing unsafe restore")
        bot.set_chat_permissions(room["chat_id"], original)
        for uid, perms in meta.get("original_member_permissions", {}).items():
            if perms and not perms.get("_admin"):
                bot.restrict_chat_member(room["chat_id"], uid, perms)
        meta["group_locked"] = False
        _save(room)
        _send(bot, room["chat_id"], "🔓 محدودیت‌های زمان بازی برداشته شد و دسترسی‌های قبلی بازگردانده شد.")
    except Exception:
        log.exception("Could not restore Mafia group permissions")
        _send(bot, room["chat_id"],
              "⚠️ بازی تمام شد، اما بازگردانی خودکار دسترسی گروه ناموفق بود. مدیر گروه باید دسترسی‌های قبلی را بررسی کند.")


def _start_game(bot, room):
    if len(room["players"]) != room["capacity"]:
        _send(bot, room["chat_id"], "هنوز ظرفیت اتاق کامل نشده است.")
        return
    # Mafia is played through the bot's private role/action messages. Never
    # change group-wide or per-member permissions: a process restart or API
    # failure must not leave the group's chat locked.
    roles = _role_deal(room)
    room["roles"] = roles
    room["alive"] = [str(p["id"]) for p in room["players"]]
    room["state"] = "playing"
    room["phase"] = "night"
    room["round_no"] = 1
    room["votes"] = {}
    room["actions"] = {}
    room["deadline"] = time.time() + PHASE_SECONDS["night"]
    _save(room)
    dm_ok = True
    for p in room["players"]:
        uid = str(p["id"])
        role = roles[uid]
        teammates = [x for x in room["players"] if roles[str(x["id"])] == "mafia" and str(x["id"]) != uid]
        extra = ""
        if role == "mafia":
            extra = "\nهم‌تیمی‌ها: " + ("، ".join(_mention(x) for x in teammates) or "تنهایی")
        text = (
            f"🎭 <b>نقش محرمانه تو: {ROLE_NAMES[role]}</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n{ROLE_GUIDES[role]}{extra}\n\n"
            f"شناسه اتاق: <code>{room['room_id']}</code>\n"
            "این پیام را برای هیچ‌کس فوروارد نکن."
        )
        try:
            _photo(bot, uid, "role", text)
        except Exception:
            dm_ok = False
            log.exception("Could not deliver private role to %s", uid)
    if not dm_ok:
        _send(bot, room["chat_id"],
              "⚠️ ارسال دست‌کم یک نقش خصوصی ناموفق بود. بازی متوقف شد تا نقش‌ها به‌صورت محرمانه تحویل داده شوند.")
        _restore_group(bot, room)
        room["state"] = "paused"
        room["phase"] = "delivery_error"
        _save(room)
        return
    _photo(bot, room["chat_id"], "night",
           "🌑 <b>شب اول فرا رسید...</b>\nچراغ‌های شهر خاموش می‌شوند. نقش‌های ویژه تصمیم‌های خود را فقط در پیوی ربات ثبت کنند.")
    _prompt_night(bot, room)


def _target_rows(room, prefix, actor):
    rows = []
    candidates = [p for p in _living(room) if str(p["id"]) != str(actor)]
    # Mafia teammates cannot target one another; detective checks may target
    # any other living player.
    if prefix == "kill":
        candidates = [
            p for p in candidates
            if room["roles"].get(str(p["id"])) != "mafia"
        ]
    for p in candidates:
        rows.append([_button(_mention(p), f"mf:{prefix}:{room['room_id']}:{p['id']}")])
    return rows


def _prompt_night(bot, room):
    mafia = [p for p in _living(room) if room["roles"].get(str(p["id"])) == "mafia"]
    for p in _living(room):
        uid = str(p["id"])
        role = room["roles"].get(uid)
        if role == "mafia":
            rows = _target_rows(room, "kill", uid)
            _send(bot, uid,
                  "🌑 <b>جلسه محرمانه مافیا</b>\nهدف موردنظر را انتخاب کن. انتخابت فقط برای ربات ثبت می‌شود.",
                  rows)
        elif role == "doctor":
            rows = [[_button("🛡️ محافظت از " + _mention(x), f"mf:save:{room['room_id']}:{x['id']}")]
                    for x in _living(room)]
            _send(bot, uid, "🩺 <b>نوبت پزشک</b>\nچه کسی را محافظت می‌کنی؟", rows)
        elif role == "detective":
            _send(bot, uid, "🔎 <b>نوبت کارآگاه</b>\nهویت کدام بازیکن را بررسی می‌کنی؟",
                  _target_rows(room, "check", uid))
    _send(bot, room["chat_id"],
          f"⏳ شب شمارهٔ {room['round_no']} آغاز شد. بازیکنان نقش‌دار در پیوی ربات انتخاب می‌کنند.\n"
          f"مهلت این مرحله: {PHASE_SECONDS['night']} ثانیه.")


def _finish_night(bot, room):
    actions = room["actions"]
    mafia_choices = actions.get("mafia", {})
    target = None
    if mafia_choices:
        counts = {}
        for chosen in mafia_choices.values():
            counts[str(chosen)] = counts.get(str(chosen), 0) + 1
        highest = max(counts.values())
        leaders = [candidate for candidate, count in counts.items() if count == highest]
        # A tie means the team did not reach consensus: no night elimination.
        target = leaders[0] if len(leaders) == 1 else None
    saved = str(actions.get("doctor", ""))
    detective = actions.get("detective")
    if detective:
        actor = str(detective.get("actor"))
        checked = str(detective.get("target"))
        result = "مافیاست" if room["roles"].get(checked) == "mafia" else "عضو مافیا نیست"
        try:
            _send(bot, actor, f"🔎 نتیجهٔ بررسی: این بازیکن <b>{result}</b>.")
        except Exception:
            pass
    eliminated = None
    if target and target != saved and target in set(map(str, room["alive"])):
        eliminated = target
        room["alive"] = [x for x in room["alive"] if str(x) != target]
    room["actions"] = {}
    winner = _winner(room)
    if eliminated:
        p = _player(room, eliminated)
        _photo(bot, room["chat_id"], "dawn",
               f"🌅 <b>صبح شد.</b>\nدر اتفاقات شب، <b>{_mention(p or {})}</b> از بازی خارج شد.")
    else:
        _photo(bot, room["chat_id"], "dawn",
               "🌅 <b>صبح شد.</b>\nاین شب کسی از بازی خارج نشد.")
    if winner:
        _end_game(bot, room, winner)
        return
    room["phase"] = "day"
    room["deadline"] = time.time() + PHASE_SECONDS["day"]
    _save(room)
    _photo(bot, room["chat_id"], "day",
           f"☀️ <b>روز شمارهٔ {room['round_no']} آغاز شد.</b>\n"
           "بازیکنان زنده فرصت گفت‌وگو و بررسی سرنخ‌ها را دارند.\n"
           f"پس از {PHASE_SECONDS['day']} ثانیه رأی‌گیری آغاز می‌شود.")


def _start_vote(bot, room):
    room["phase"] = "vote"
    room["votes"] = {}
    room["deadline"] = time.time() + PHASE_SECONDS["vote"]
    _save(room)
    rows = []
    for p in _living(room):
        rows.append([_button("🗳️ رأی به " + _mention(p), f"mf:vote:{room['room_id']}:{p['id']}")])
    _photo(bot, room["chat_id"], "vote",
           "⚖️ <b>زمان رأی‌گیری فرا رسید.</b>\nهر بازیکن زنده فقط یک رأی دارد. رأی محرمانه است.",
           rows)


def _finish_vote(bot, room):
    votes = room["votes"]
    counts = {}
    for voter, target in votes.items():
        if voter in set(map(str, room["alive"])) and target in set(map(str, room["alive"])):
            counts[target] = counts.get(target, 0) + 1
    eliminated = None
    if counts:
        top = max(counts.values())
        winners = sorted([k for k, v in counts.items() if v == top])
        if len(winners) == 1:
            eliminated = winners[0]
    if eliminated:
        room["alive"] = [x for x in room["alive"] if str(x) != eliminated]
        p = _player(room, eliminated)
        role = ROLE_NAMES.get(room["roles"].get(eliminated), "نامشخص")
        _photo(bot, room["chat_id"], "verdict",
               f"📣 <b>نتیجهٔ رأی‌گیری</b>\n{_mention(p or {})} از بازی خارج شد.\n"
               f"نقش او: <b>{role}</b>")
    else:
        _photo(bot, room["chat_id"], "verdict",
               "📣 <b>نتیجهٔ رأی‌گیری</b>\nرأی‌ها مساوی شد؛ این دور کسی از بازی خارج نمی‌شود.")
    winner = _winner(room)
    if winner:
        _end_game(bot, room, winner)
        return
    room["round_no"] += 1
    room["phase"] = "night"
    room["votes"] = {}
    room["actions"] = {}
    room["deadline"] = time.time() + PHASE_SECONDS["night"]
    _save(room)
    _photo(bot, room["chat_id"], "night",
           f"🌑 شب شمارهٔ {room['round_no']} آغاز شد. شهر دوباره در سکوت فرو می‌رود.")
    _prompt_night(bot, room)


def _winner(room):
    alive_roles = [room["roles"].get(str(uid)) for uid in room["alive"]]
    mafia = alive_roles.count("mafia")
    town = len(alive_roles) - mafia
    if mafia == 0:
        return "town"
    if mafia >= town:
        return "mafia"
    return None


def _end_game(bot, room, winner):
    _restore_group(bot, room)
    room["state"] = "finished"
    room["phase"] = "finished"
    room["deadline"] = 0
    _save(room)
    winning_ids = [str(p["id"]) for p in room["players"] if (room["roles"].get(str(p["id"])) == "mafia" if winner == "mafia" else room["roles"].get(str(p["id"])) != "mafia")]
    try:
        from game_hub_service import record_match
        record_match(room["room_id"], "mafia", room["chat_id"], room["players"], winning_ids)
    except Exception:
        # A statistics failure must never prevent the final game result.
        log.exception("Could not record Mafia match statistics")
    team = "🎉 شهروندان" if winner == "town" else "🕶️ مافیا"
    lines = ["🏆 <b>پایان بازی!</b>", f"برنده: <b>{team}</b>", "", "🎭 <b>نقش‌های بازی:</b>"]
    for p in room["players"]:
        role = ROLE_NAMES.get(room["roles"].get(str(p["id"])), "نامشخص")
        status = "در بازی ماند" if str(p["id"]) in set(map(str, room["alive"])) else "از بازی خارج شد"
        lines.append(f"• {_mention(p)} — {role} ({status})")
    lines += ["", "『 Masih Hackring 』"]
    _photo(bot, room["chat_id"], "result", "\n".join(lines),
           [[_button("🔁 بازی جدید", "mf:new")]])
    for p in room["players"]:
        try:
            _send(bot, p["id"], f"بازی اتاق {room['room_id']} تمام شد. نتیجه در گروه اعلام شد.")
        except Exception:
            pass


def handle_callback(bot, callback):
    data = callback.get("data", "")
    actor = callback.get("from") or callback.get("from_user") or callback.get("user") or {}
    uid = str(actor.get("id", ""))
    if not data.startswith("mf:"):
        return False
    try:
        bot.answer_callback(callback.get("id") or callback.get("callback_id") or callback.get("callback_query_id"), "درخواست دریافت شد؛ در حال بررسی...")
    except Exception:
        pass
    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    if action == "new":
        if not access_status(uid)[0]:
            _send(bot, uid, "⛔ دسترسی فعال نداری. ابتدا /start را اجرا کن یا اشتراک را تمدید کن.")
            return True
        msg = callback.get("message") or {}
        chat = msg.get("chat") or {}
        if chat.get("type") not in ("group", "supergroup") or not _can_manage_mafia(bot, chat.get("id"), actor):
            _send(bot, chat.get("id") or uid, "⛔ ایجاد اتاق مافیا فقط برای مالک اصلی، مدیر سامانه یا مدیر تأییدشده همین گروه مجاز است.")
            return True
        create_lobby(bot, chat.get("id"), uid, actor.get("first_name", ""))
        return True
    if action in ("size", "join", "refresh", "cancel", "start", "leave"):
        room = _get(parts[2]) if len(parts) > 2 else None
        if not room:
            return True
        if action == "size":
            if str(room["creator_id"]) != uid or room["state"] != "choosing":
                return True
            try:
                capacity = int(parts[3])
            except (IndexError, TypeError, ValueError):
                return True
            if capacity not in (6, 8, 10):
                return True
            room["capacity"] = capacity
            callback_message = callback.get("message") or {}
            if callback_message.get("message_id") is not None:
                room["message_id"] = str(callback_message["message_id"])
            room["state"] = "lobby"
            _save(room)
            _lobby_update(bot, room)
        elif action == "join":
            if not access_status(uid)[0]:
                _send(bot, uid, "⛔ برای ورود به بازی باید دسترسی فعال داشته باشی. /start را اجرا کن یا اشتراک را تمدید کن.")
                return True
            if room["state"] != "lobby" or len(room["players"]) >= room["capacity"]:
                return True
            if _player(room, uid):
                _send(bot, uid, "قبلاً در این اتاق ثبت‌نام کرده‌ای.")
                return True
            try:
                _send(bot, uid, "برای دریافت نقش مخفی و انجام انتخاب‌های شبانه، پیوی ربات فعال است. اگر این اولین بار است /start را بزن.")
            except Exception:
                _send(bot, room["chat_id"], "ابتدا در پیوی ربات /start را بزن و دوباره ثبت‌نام کن.")
                return True
            room["players"].append({"id": uid, "name": actor.get("first_name") or actor.get("username") or f"بازیکن {len(room['players'])+1}"})
            _save(room)
            _lobby_update(bot, room)
            if len(room["players"]) == room["capacity"]:
                _photo(bot, room["chat_id"], "role",
                       "✅ <b>ظرفیت تکمیل شد!</b> همه بازیکنان ثبت‌نام کردند؛ گردانندهٔ خودکار بازی را آغاز می‌کند.")
                _start_game(bot, room)
        elif action == "refresh":
            if room["state"] == "lobby":
                _lobby_update(bot, room)
        elif action == "leave":
            if room["state"] != "lobby":
                return True
            player = _player(room, uid)
            if not player:
                return True
            if uid == str(room["creator_id"]):
                room["state"] = "cancelled"
                _save(room)
                _send(bot, room["chat_id"], "🚪 سازنده از اتاق خارج شد؛ اتاق مافیا لغو شد.")
                return True
            room["players"] = [p for p in room["players"] if str(p["id"]) != uid]
            _save(room)
            _lobby_update(bot, room)
            _send(bot, uid, "از اتاق مافیا خارج شدی.")
        elif action == "cancel":
            if uid != str(room["creator_id"]):
                return True
            room["state"] = "cancelled"
            _save(room)
            _send(bot, room["chat_id"], "اتاق مافیا توسط سازنده لغو شد.")
        elif action == "start":
            if uid != str(room["creator_id"]) or room["state"] != "lobby":
                return True
            _start_game(bot, room)
        return True
    if action in ("kill", "save", "check", "vote"):
        room = _get(parts[2]) if len(parts) > 2 else None
        target = str(parts[3]) if len(parts) > 3 else ""
        if not room or room["state"] != "playing" or uid not in set(map(str, room["alive"])):
            return True
        # A delayed callback must not be accepted after the current phase ended.
        if room.get("deadline") and time.time() >= float(room["deadline"]):
            tick(bot)
            _send(bot, uid, "⏱️ مهلت این مرحله تمام شده است؛ انتخاب جدید ثبت نشد.")
            return True
        if target not in set(map(str, room["alive"])):
            _send(bot, uid, "این بازیکن دیگر در بازی نیست.")
            return True
        role = room["roles"].get(uid)
        if action == "kill" and (
            room["phase"] != "night" or role != "mafia" or target == uid
            or room["roles"].get(target) == "mafia"
        ):
            _send(bot, uid, "⛔ انتخاب هم‌تیمی یا هدف نامعتبر پذیرفته نمی‌شود.")
            return True
        if action == "save" and (room["phase"] != "night" or role != "doctor"):
            return True
        if action == "check" and (room["phase"] != "night" or role != "detective" or target == uid):
            return True
        if action == "vote" and (room["phase"] != "vote" or target == uid):
            return True
        if action == "vote" and uid in room["votes"]:
            _send(bot, uid, "🗳️ رأی تو قبلاً ثبت شده است؛ در هر مرحله فقط یک رأی مجاز است.")
            return True
        # Each special role gets one locked action per night. This prevents
        # callback-spam from silently replacing a previously submitted choice.
        if action == "kill" and uid in room["actions"].get("mafia", {}):
            _send(bot, uid, "🌑 انتخاب شبانه‌ات قبلاً ثبت شده است.")
            return True
        if action == "save" and "doctor" in room["actions"]:
            _send(bot, uid, "🛡️ انتخاب پزشک برای این شب قبلاً ثبت شده است.")
            return True
        if action == "check" and "detective" in room["actions"]:
            _send(bot, uid, "🔎 بررسی کارآگاه برای این شب قبلاً ثبت شده است.")
            return True
        if action == "kill":
            room["actions"].setdefault("mafia", {})[uid] = target
            _send(bot, uid, "🌑 انتخابت محرمانه ثبت شد.")
        elif action == "save":
            room["actions"]["doctor"] = target
            _send(bot, uid, "🛡️ انتخاب محافظت ثبت شد.")
        elif action == "check":
            room["actions"]["detective"] = {"actor": uid, "target": target}
            _send(bot, uid, "🔎 درخواست بررسی ثبت شد.")
        else:
            room["votes"][uid] = target
            _send(bot, uid, "🗳️ رأی محرمانه‌ات ثبت شد.")
        _save(room)
        if action == "vote" and len(room["votes"]) >= len(room["alive"]):
            _finish_vote(bot, room)
        return True
    return True


def handle_message(bot, message):
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    chat_id = chat.get("id")
    uid = str(sender.get("id", ""))
    text = (message.get("text") or "").strip()
    if not chat_id or not uid:
        return False
    if text in ("/mafia", "/mafia@MASIH_GUARD_BALE", "مافیا", "مافیای آنلاین"):
        if (chat or {}).get("type") not in ("group", "supergroup"):
            _send(bot, chat_id, "🎭 مافیا فقط داخل گروه قابل اجراست؛ ابتدا ربات را به گروه اضافه کنید.")
            return True
        if not _can_manage_mafia(bot, chat_id, sender):
            _send(bot, chat_id, "⛔ شروع مافیا فقط برای مالک ربات، مدیر ربات یا مدیر همین گروه مجاز است.")
            return True
        create_lobby(bot, chat_id, uid, sender.get("first_name", ""))
        return True
    room = _active_for_chat(chat_id)
    if room and room["state"] == "playing" and room["phase"] in ("night", "vote"):
        if uid in set(map(str, room["alive"])) and room["phase"] == "night":
            # The group is not permission-locked; remind each living player only
            # once per night so ordinary chat cannot flood the group with bot replies.
            notices = room.setdefault("meta", {}).setdefault("night_notice_round", {})
            round_no = str(room.get("round_no", 0))
            if notices.get(uid) != round_no:
                notices[uid] = round_no
                _save(room)
                _send(bot, chat_id, "🌑 مرحله شب آغاز شد. نقش‌هایی که امکان اقدام ویژه دارند، باید انتخاب محرمانه خود را در گفت‌وگوی خصوصی ربات ثبت کنند.")
            return True
    return False


def tick(bot):
    """Advance expired phases. Call periodically from the polling loop."""
    now = time.time()
    with _db() as con:
        rows = con.execute(
            "SELECT room_id FROM mafia_rooms WHERE state='playing' AND deadline>0 AND deadline<=?",
            (now,),
        ).fetchall()
    for row in rows:
        room = _get(row["room_id"])
        if not room or room["state"] != "playing":
            continue
        if room["phase"] == "night":
            _finish_night(bot, room)
        elif room["phase"] == "day":
            _start_vote(bot, room)
        elif room["phase"] == "vote":
            _finish_vote(bot, room)
