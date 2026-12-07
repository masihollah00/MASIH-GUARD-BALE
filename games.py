"""Playable chat games for MASIH GUARD BALE.

Games are deliberately text/callback based and persist in SQLite. They do not
pretend that catalogue-only titles are playable.
"""
import html
import json
import random
import sqlite3
import time
import uuid
from config import DB_PATH

WORDS = ["کتاب", "باران", "آسمان", "دوستی", "مدرسه", "پنجره", "ستاره", "دریا", "بهار", "کامپیوتر"]
QUIZ = [
    ("پایتخت ایران کدام شهر است؟", ["تهران", "اصفهان", "شیراز"], 0),
    ("کدام سیاره به سیاره سرخ معروف است؟", ["زهره", "مریخ", "مشتری"], 1),
    ("حاصل ۹ × ۷ چند است؟", ["۵۶", "۶۳", "۷۲"], 1),
    ("کدام جانور پستاندار است؟", ["کوسه", "دلفین", "قورباغه"], 1),
    ("آب در فشار معمولی در چند درجه می‌جوشد؟", ["۱۰۰", "۵۰", "۱۵۰"], 0),
]

def _db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("""CREATE TABLE IF NOT EXISTS mg_games(
        game_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, kind TEXT NOT NULL,
        state TEXT NOT NULL, data TEXT NOT NULL, updated REAL NOT NULL
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_mg_games_chat ON mg_games(chat_id, state)")
    return con

def _save(game_id, chat_id, kind, state, data):
    with _db() as con:
        con.execute("""INSERT INTO mg_games(game_id,chat_id,kind,state,data,updated)
        VALUES(?,?,?,?,?,?) ON CONFLICT(game_id) DO UPDATE SET
        state=excluded.state,data=excluded.data,updated=excluded.updated""",
        (str(game_id), str(chat_id), kind, state, json.dumps(data, ensure_ascii=False), time.time()))

def _get(game_id):
    with _db() as con:
        row=con.execute("SELECT * FROM mg_games WHERE game_id=?", (str(game_id),)).fetchone()
    if not row: return None
    item=dict(row); item["data"]=json.loads(item["data"]); return item

def _active(chat_id, kind=None):
    with _db() as con:
        if kind:
            row=con.execute("SELECT * FROM mg_games WHERE chat_id=? AND kind=? AND state='active' ORDER BY updated DESC LIMIT 1",(str(chat_id),kind)).fetchone()
        else:
            row=con.execute("SELECT * FROM mg_games WHERE chat_id=? AND state='active' ORDER BY updated DESC LIMIT 1",(str(chat_id),)).fetchone()
    if not row: return None
    item=dict(row); item["data"]=json.loads(item["data"]); return item

def _send(bot, chat_id, text, keyboard=None):
    payload={"parse_mode":"HTML"}
    if keyboard: payload["reply_markup"]={"inline_keyboard":keyboard}
    return bot.send_message(chat_id, text, **payload)

def _btn(label, data):
    return {"text":label,"callback_data":data}

def games_menu():
    return (
        "🎮 <b>مرکز سرگرمی‌های گروهی | MASIH GUARD</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "بازی موردنظر را انتخاب کنید تا اتاق آن در همین گروه ایجاد شود.\n"
        "<i>بازی‌ها صرفاً برای سرگرمی و امتیازدهی غیرمالی طراحی شده‌اند؛ هیچ شرط‌بندی یا پرداختی در آن‌ها وجود ندارد.</i>"
    )


def games_keyboard():
    # Basic tic-tac-toe, dice and guessing games are retired from the public menu.
    return []


def _four_keyboard(gid, board):
    return [[_btn(board[r*7+c] or str(c+1),f"gm:c4:{gid}:{c}") for c in range(7)] for r in range(6)]

def _four_winner(board, mark):
    for r in range(6):
        for col in range(7):
            if board[r*7+col] != mark: continue
            for dr,dc in ((0,1),(1,0),(1,1),(1,-1)):
                cells=[]
                for step in range(4):
                    rr,cc=r+dr*step,col+dc*step
                    if 0<=rr<6 and 0<=cc<7: cells.append(board[rr*7+cc])
                if len(cells)==4 and all(v==mark for v in cells): return True
    return False

def _can_cancel_game(bot, chat_id, sender, data):
    uid = str((sender or {}).get("id", ""))
    owners = set()
    for key in ("creator", "host", "artist"):
        if data.get(key) is not None:
            owners.add(str(data[key]))
    players = data.get("players")
    if isinstance(players, list) and players:
        first = players[0]
        owners.add(str(first.get("id")) if isinstance(first, dict) else str(first))
    if uid and uid in owners:
        return True
    try:
        from moderation_service import is_group_admin
        return is_group_admin(bot, chat_id, uid) is True
    except Exception:
        return False


def start_game(bot, message):
    chat=(message.get("chat") or {})
    sender=(message.get("from") or message.get("from_user") or {})
    chat_id=chat.get("id"); uid=str(sender.get("id",""))
    text=(message.get("text") or "").strip().casefold()
    if chat.get("type") not in ("group","supergroup"):
        _send(bot,chat_id,"🎮 این بخش مخصوص بازی‌های گروهی است. لطفاً ربات را در گروه موردنظر باز کنید و بازی را از همان‌جا آغاز کنید.")
        return True
    triggers=("دوز","/دوز","/tic","چهار در یک ردیف","چهاردر یک ردیف","/four","حدس عدد","/حدس","/guess","حدس کلمه","/حدسکلمه","/word",
              "مسابقه","اطلاعات عمومی","/quiz","تاس","/تاس","/dice","زنجیره کلمات","/wordchain","لغو بازی")
    retired = {"دوز", "/دوز", "/tic", "چهار در یک ردیف", "چهاردر یک ردیف", "/four",
               "حدس عدد", "/حدس", "/guess", "حدس کلمه", "/حدسکلمه", "/word",
               "تاس", "/تاس", "/dice", "مسابقه", "اطلاعات عمومی", "/quiz", "زنجیره کلمات", "/wordchain"}
    if text in retired:
        _send(bot, chat_id, "این بازی ساده از فهرست خارج شده است؛ از بخش بازی‌ها، لودو یا مار و پله را انتخاب کن.")
        return True
    if text in triggers or _active(chat_id):
        from moderation_service import ensure_group_trial
        if not ensure_group_trial(bot, message):
            return True
    if text in triggers and text != "لغو بازی":
        from extended_games import _active as _extended_active
        if _extended_active(chat_id):
            _send(bot,chat_id,"⚠️ در حال حاضر یک بازی دیگر در این گروه جریان دارد. پس از پایان یا لغو آن، می‌توانید اتاق تازه‌ای ایجاد کنید.")
            return True
    if text in ("دوز","/دوز","/tic"):
        if _active(chat_id):
            _send(bot,chat_id,"⚠️ یک بازی فعال در این گروه شناسایی شد. برای جلوگیری از تداخل نوبت‌ها، ابتدا همان بازی را به پایان برسانید.")
            return True
        gid=uuid.uuid4().hex[:8]
        data={"board":[" "]*9,"players":[uid],"names":[sender.get("first_name") or "بازیکن اول"],"turn":0}
        _save(gid,chat_id,"tic","active",data)
        kb=[[_btn(str(i+1),f"gm:tic:{gid}:{i}") for i in range(r*3,r*3+3)] for r in range(3)]
        kb.append([_btn("➕ پیوستن بازیکن دوم",f"gm:join:{gid}")])
        _send(bot,chat_id,"⭕ <b>اتاق بازی ایجاد شد</b>\nاتاق آماده است؛ برگزارکننده می‌تواند منتظر پیوستن بازیکن دوم بماند.",kb)
        return True
    if text in ("چهار در یک ردیف","چهاردر یک ردیف","/four"):
        if _active(chat_id):
            _send(bot,chat_id,"⚠️ ابتدا بازی فعال گروه را تمام کنید.")
            return True
        gid=uuid.uuid4().hex[:8]
        data={"board":[""]*42,"players":[uid],"names":[sender.get("first_name") or "بازیکن اول"],"turn":0}
        _save(gid,chat_id,"four","active",data)
        _send(bot,chat_id,"🟡 <b>اتاق چهار در یک ردیف آماده است</b>\nبازیکن دوم می‌تواند از طریق دکمه زیر به رقابت بپیوندد.",[[_btn("➕ پیوستن بازیکن دوم",f"gm:c4join:{gid}")]])
        return True
    if text in ("حدس عدد","/حدس","/guess"):
        if _active(chat_id):
            _send(bot,chat_id,"⚠️ ابتدا بازی فعال گروه را تمام کنید.")
            return True
        gid=uuid.uuid4().hex[:8]
        data={"secret":random.randint(1,50),"tries":0,"max":7,"players":[]}
        _save(gid,chat_id,"number","active",data)
        _send(bot,chat_id,f"🔢 <b>حدس عدد شروع شد!</b>\nیک عدد بین ۱ تا ۵۰ انتخاب شده است. هر عضو می‌تواند حدس خود را با این قالب ارسال کند: <code>حدس ۲۵</code>\nحداکثر ۷ فرصت برای حدس دارید.")
        return True
    if text in ("حدس کلمه","/حدسکلمه","/word"):
        if _active(chat_id):
            _send(bot,chat_id,"⚠️ ابتدا بازی فعال گروه را تمام کنید.")
            return True
        word=random.choice(WORDS); gid=uuid.uuid4().hex[:8]
        data={"word":word,"scramble":"".join(random.sample(list(word),len(word))),"winner":None}
        _save(gid,chat_id,"word","active",data)
        _send(bot,chat_id,f"🔤 <b>حدس واژه</b>\nحروف را مرتب کن و پاسخ را بفرست:\n<code>{html.escape(data['scramble'])}</code>\nبرای لغو بازی، عبارت <code>لغو بازی</code> را ارسال کنید.")
        return True
    if text in ("مسابقه","اطلاعات عمومی","/quiz"):
        if _active(chat_id):
            _send(bot,chat_id,"⚠️ ابتدا بازی فعال گروه را تمام کنید.")
            return True
        gid=uuid.uuid4().hex[:8]; q=random.choice(QUIZ)
        data={"question":q[0],"options":q[1],"answer":q[2],"scores":{}}
        _save(gid,chat_id,"quiz","active",data)
        kb=[[_btn(f"{i+1}) {v}",f"gm:quiz:{gid}:{i}")] for i,v in enumerate(q[1])]
        _send(bot,chat_id,"🧠 <b>مسابقه اطلاعات عمومی</b>\n"+q[0],kb)
        return True
    if text in ("تاس","/تاس","/dice"):
        value=random.randint(1,6)
        _send(bot,chat_id,f"🎲 نتیجه تاس: <b>{value}</b>")
        return True
    if text in ("زنجیره کلمات","/wordchain"):
        if _active(chat_id):
            _send(bot,chat_id,"⚠️ ابتدا بازی فعال گروه را تمام یا لغو کنید.")
            return True
        gid=uuid.uuid4().hex[:8]
        _save(gid,chat_id,"chain","active",{"last":"","used":[],"turn_user":uid})
        _send(bot,chat_id,"🔗 <b>زنجیره کلمات آغاز شد!</b>\nیک واژه ارسال کنید؛ بازیکن بعدی باید با آخرین حرف آن، واژه تازه‌ای بسازد.")
        return True
    if text=="لغو بازی":
        game=_active(chat_id)
        if game:
            if not _can_cancel_game(bot, chat_id, sender, game["data"]):
                _send(bot, chat_id, "⛔ فقط سازنده بازی یا مدیر گروه می‌تواند آن را لغو کند.")
                return True
            _save(game["game_id"],chat_id,game["kind"],"finished",game["data"])
            _send(bot,chat_id,"🛑 بازی پایه لغو شد.")
            return True
        from extended_games import _active as _extended_active, _save as _extended_save
        extended=_extended_active(chat_id)
        if extended:
            if not _can_cancel_game(bot, chat_id, sender, extended["data"]):
                _send(bot, chat_id, "⛔ فقط برگزارکننده بازی یا مدیر گروه می‌تواند آن را لغو کند.")
                return True
            _extended_save(extended["game_id"],chat_id,extended["kind"],"finished",extended["data"])
            _send(bot,chat_id,"🛑 بازی پیشرفته لغو شد.")
            return True
        from advanced_board_games import _active as _board_active, _save as _board_save
        board_game = _board_active(chat_id)
        if board_game:
            if not _can_cancel_game(bot, chat_id, sender, board_game["data"]):
                _send(bot, chat_id, "⛔ فقط سازنده بازی یا مدیر گروه می‌تواند آن را لغو کند.")
                return True
            _board_save(board_game["game_id"], chat_id, board_game["kind"], "finished", board_game["data"])
            _send(bot, chat_id, "🛑 بازی رومیزی لغو شد.")
            return True
        from battleship_game import _active as _battleship_active, _save as _battleship_save
        battle = _battleship_active(chat_id)
        if battle:
            if not _can_cancel_game(bot, chat_id, sender, battle["data"]):
                _send(bot, chat_id, "⛔ فقط سازنده بازی یا مدیر گروه می‌تواند آن را لغو کند.")
                return True
            _battleship_save(battle["game_id"], chat_id, "cancelled", battle["data"])
            _send(bot, chat_id, "🛑 نبرد دریایی لغو شد.")
            return True
        from chess_game import _active as _chess_active, _save as _chess_save
        chess = _chess_active(chat_id)
        if chess:
            if not _can_cancel_game(bot, chat_id, sender, chess["data"]):
                _send(bot, chat_id, "⛔ فقط سازنده بازی یا مدیر گروه می‌تواند آن را لغو کند.")
                return True
            _chess_save(chess["game_id"], chat_id, "cancelled", chess["data"])
            _send(bot, chat_id, "🛑 بازی شطرنج لغو شد.")
            return True
        _send(bot,chat_id,"بازی فعالی برای لغو پیدا نشد.")
        return True
    if text.startswith("حدس "):
        game=_active(chat_id,"number")
        if not game: return False
        try: guess=int(text.split(maxsplit=1)[1])
        except Exception:
            _send(bot,chat_id,"لطفاً عددی معتبر بین ۱ تا ۵۰ ارسال کنید."); return True
        if not 1<=guess<=50:
            _send(bot,chat_id,"عدد واردشده باید بین ۱ تا ۵۰ باشد."); return True
        d=game["data"]; d["tries"]+=1
        if guess==d["secret"]:
            _save(game["game_id"],chat_id,"number","finished",d)
            _send(bot,chat_id,f"🏆 آفرین! عدد درست <b>{guess}</b> بود. در {d['tries']} تلاش پیدا شد.")
        elif d["tries"]>=d["max"]:
            _save(game["game_id"],chat_id,"number","finished",d)
            _send(bot,chat_id,f"⌛ فرصت تمام شد! عدد درست <b>{d['secret']}</b> بود.")
        else:
            hint="بزرگ‌تر" if guess<d["secret"] else "کوچک‌تر"
            _save(game["game_id"],chat_id,"number","active",d)
            _send(bot,chat_id,f"❌ عدد مخفی از {hint} است. تلاش {d['tries']}/{d['max']}.")
        return True
    if text and not text.startswith("/") and chat.get("type") in ("group","supergroup"):
        game=_active(chat_id)
        if game and game["kind"]=="word":
            d=game["data"]
            if text.replace(" ","")==d["word"]:
                _save(game["game_id"],chat_id,"word","finished",d)
                _send(bot,chat_id,f"🏆 درست حدس زدی! پاسخ <b>{html.escape(d['word'])}</b> بود.")
            else:
                _send(bot,chat_id,"❌ پاسخ درست نیست؛ دوباره تلاش کنید.")
            return True
        if game and game["kind"]=="chain":
            d=game["data"]; word=text.strip()
            if len(word)<2 or word in d["used"]:
                _send(bot,chat_id,"واژه باید تازه و دست‌کم دو حرف داشته باشد."); return True
            if d["last"] and word[0]!=d["last"][-1]:
                _send(bot,chat_id,f"واژه باید با «{d['last'][-1]}» شروع شود."); return True
            d["used"].append(word); d["last"]=word
            _save(game["game_id"],chat_id,"chain","active",d)
            _send(bot,chat_id,f"✅ ثبت شد: <b>{html.escape(word)}</b>\nنوبت کلمه‌ای با حرف «{html.escape(word[-1])}» است.")
            return True
    return False

def handle_callback(bot, callback):
    data=str(callback.get("data") or "")
    if not data.startswith("gm:"): return False
    actor=callback.get("from") or callback.get("from_user") or {}
    uid=str(actor.get("id",""))
    parts=data.split(":")
    try:
        bot.answer_callback(callback.get("id") or callback.get("callback_query_id"),"ثبت شد")
    except Exception: pass
    action=parts[1] if len(parts)>1 else ""
    if action == "start":
        if len(parts) < 3:
            return True
        chat = (callback.get("message") or {}).get("chat") or {}
        chat_id = chat.get("id")
        if chat.get("type") not in ("group", "supergroup"):
            _send(bot, chat_id, "🎮 برای اجرای بازی گروهی، پنل را از داخل گروه موردنظر باز کنید و بازی دلخواه را همان‌جا انتخاب کنید.")
            return True
        game_names = {
            "tic": "دوز", "number": "حدس عدد", "word": "حدس کلمه",
            "quiz": "مسابقه", "chain": "زنجیره کلمات", "dice": "تاس",
            "four": "چهار در یک ردیف",
        }
        command = game_names.get(parts[2])
        if not command:
            return True
        synthetic = {
            "chat": chat,
            "from": actor,
            "text": command,
        }
        start_game(bot, synthetic)
        return True
    if action == "cancel":
        chat = (callback.get("message") or {}).get("chat") or {}
        synthetic = {"chat": chat, "from": actor, "text": "لغو بازی"}
        start_game(bot, synthetic)
        return True
    gid=parts[2] if len(parts)>2 else ""
    game=_get(gid)
    if not game or game["state"]!="active": return True
    d=game["data"]; chat_id=game["chat_id"]
    if action=="join" and game["kind"]=="tic":
        if uid in d["players"] or len(d["players"])>=2: return True
        d["players"].append(uid); d["names"].append(actor.get("first_name") or "بازیکن دوم")
        _save(gid,chat_id,"tic","active",d)
        kb=[[_btn("❌" if v=="X" else "⭕" if v=="O" else str(i+1),f"gm:tic:{gid}:{i}") for i,v in enumerate(d["board"][r*3:r*3+3],r*3)] for r in range(3)]
        _send(bot,chat_id,"⭕ <b>بازی دوز شروع شد!</b>\nاکنون نوبت بازیکن اول است.",kb)
        return True
    if action=="c4join" and game["kind"]=="four":
        if uid in d["players"] or len(d["players"])>=2: return True
        d["players"].append(uid); d["names"].append(actor.get("first_name") or "بازیکن دوم")
        _save(gid,chat_id,"four","active",d)
        kb=_four_keyboard(gid,d["board"])
        _send(bot,chat_id,"🟡 <b>چهار در یک ردیف شروع شد!</b>\nنوبت بازیکن اول است.",kb)
        return True
    if action=="c4" and game["kind"]=="four":
        if len(d["players"])!=2 or uid!=d["players"][d["turn"]]: return True
        try: col=int(parts[3])
        except Exception: return True
        if not 0<=col<7: return True
        cell=next((r*7+col for r in range(5,-1,-1) if not d["board"][r*7+col]),None)
        if cell is None: return True
        mark="🟡" if d["turn"]==0 else "🔴"
        d["board"][cell]=mark
        winner=_four_winner(d["board"],mark)
        draw=all(d["board"])
        kb=_four_keyboard(gid,d["board"])
        if winner or draw:
            _save(gid,chat_id,"four","finished",d)
            _send(bot,chat_id,("🏆 برنده: <b>"+html.escape(d["names"][d["turn"]])+"</b>") if winner else "🤝 بازی مساوی شد.",kb)
        else:
            d["turn"]=1-d["turn"]; _save(gid,chat_id,"four","active",d)
            _send(bot,chat_id,f"🟡 نوبت: <b>{html.escape(d['names'][d['turn']])}</b>",kb)
        return True
    if action=="tic" and game["kind"]=="tic":
        if len(d["players"])!=2 or uid!=d["players"][d["turn"]]: return True
        try: cell=int(parts[3])
        except Exception: return True
        if not 0<=cell<9 or d["board"][cell]!=" ": return True
        mark="X" if d["turn"]==0 else "O"; d["board"][cell]=mark
        wins=((0,1,2),(3,4,5),(6,7,8),(0,3,6),(1,4,7),(2,5,8),(0,4,8),(2,4,6))
        winner=any(all(d["board"][i]==mark for i in line) for line in wins)
        draw=" " not in d["board"]
        kb=[[_btn("❌" if v=="X" else "⭕" if v=="O" else "▫️",f"gm:tic:{gid}:{i}") for i,v in enumerate(d["board"][r*3:r*3+3],r*3)] for r in range(3)]
        if winner or draw:
            _save(gid,chat_id,"tic","finished",d)
            _send(bot,chat_id,("🏆 برنده: "+html.escape(d["names"][d["turn"]])) if winner else "🤝 بازی مساوی شد.",kb)
        else:
            d["turn"]=1-d["turn"]; _save(gid,chat_id,"tic","active",d)
            _send(bot,chat_id,f"⭕ نوبت: <b>{html.escape(d['names'][d['turn']])}</b>",kb)
        return True
    if action=="quiz" and game["kind"]=="quiz":
        try: answer=int(parts[3])
        except Exception: return True
        if answer==d["answer"]:
            _save(gid,chat_id,"quiz","finished",d)
            _send(bot,chat_id,f"🏆 پاسخ درست! جواب: <b>{html.escape(d['options'][d['answer']])}</b>")
        else:
            _send(bot,chat_id,"❌ پاسخ درست نبود. مسابقه تمام شد.")
            _save(gid,chat_id,"quiz","finished",d)
        return True
    return True
