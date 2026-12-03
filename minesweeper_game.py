"""Skill-based Minesweeper for MASIH GUARD. No wagers or point deductions."""
import json, random, sqlite3, time, uuid
from config import DB_PATH
SIZE=5
MINES=5
PREFIX="ms"

def _db():
    con=sqlite3.connect(str(DB_PATH),timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("""CREATE TABLE IF NOT EXISTS mg_mines(
        game_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, user_id TEXT NOT NULL,
        state TEXT NOT NULL, data TEXT NOT NULL, updated REAL NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS mg_mines_records(
        user_id TEXT PRIMARY KEY, wins INTEGER NOT NULL DEFAULT 0, best_seconds REAL)""")
    return con

def _save(gid,chat,uid,state,data):
    with _db() as con:
        con.execute("""INSERT INTO mg_mines VALUES(?,?,?,?,?,?)
        ON CONFLICT(game_id) DO UPDATE SET state=excluded.state,data=excluded.data,updated=excluded.updated""",
        (gid,str(chat),str(uid),state,json.dumps(data),time.time()))

def _load(gid):
    with _db() as con: row=con.execute("SELECT * FROM mg_mines WHERE game_id=?",(gid,)).fetchone()
    return None if not row else {"id":row[0],"chat":row[1],"uid":row[2],"state":row[3],"data":json.loads(row[4])}

def _board(gid,d,finished=False):
    rows=[]
    for r in range(SIZE):
        row=[]
        for c in range(SIZE):
            i=r*SIZE+c
            if d["seen"][i]: label=("💣" if i in d["mines"] else (str(d["numbers"][i]) if d["numbers"][i] else "▫️")); action=f"{PREFIX}:noop:{gid}"
            elif finished and i in d["mines"]: label="💣"; action=f"{PREFIX}:noop:{gid}"
            else: label="⬜"; action=f"{PREFIX}:open:{gid}:{r}:{c}"
            row.append({"text":label,"callback_data":action})
        rows.append(row)
    rows.append([{"text":"🔄 بازی جدید","callback_data":f"{PREFIX}:new"}] if finished else [{"text":"🏳️ پایان بازی","callback_data":f"{PREFIX}:end:{gid}"}])
    return rows

def _new_data(): return {"mines":[],"seen":[False]*25,"numbers":[0]*25,"started":None,"safe":0}

def _place(d,first):
    d["mines"]=random.sample([i for i in range(25) if i!=first],MINES)
    for i in range(25):
        r,c=divmod(i,SIZE)
        d["numbers"][i]=sum((rr*SIZE+cc) in d["mines"] for rr in range(max(0,r-1),min(SIZE,r+2)) for cc in range(max(0,c-1),min(SIZE,c+2)) if (rr,cc)!=(r,c))

def start_game(bot,message):
    chat=message.get("chat") or {}; sender=message.get("from") or {}
    chat_id=chat.get("id"); uid=str(sender.get("id",""))
    if chat.get("type") not in ("group","supergroup") or not uid:
        bot.send_message(chat_id,"💣 میدان مین را از داخل یک گروه بله اجرا کن."); return True
    from moderation_service import ensure_group_trial
    if not ensure_group_trial(bot,message): return True
    gid=uuid.uuid4().hex[:8]; d=_new_data(); _save(gid,chat_id,uid,"active",d)
    bot.send_message(chat_id,"💣 <b>میدان مین | چالش فکری</b>\nصفحه ۵×۵ و ۵ مین. فقط سازنده می‌تواند خانه‌ها را باز کند؛ اولین انتخاب همیشه امن است.\nبدون شرط‌بندی، گروگذاری یا کسر امتیاز.",parse_mode="HTML",reply_markup={"inline_keyboard":_board(gid,d)})
    return True

def _update_board(bot, callback, game, text, data, finished=False, parse_mode=None):
    """Update the existing game message so each move stays on one board."""
    message = callback.get("message") or {}
    message_id = message.get("message_id")
    kwargs = {"reply_markup": {"inline_keyboard": _board(game["id"], data, finished)}}
    if parse_mode:
        kwargs["parse_mode"] = parse_mode
    if message_id is not None:
        try:
            bot.edit_message_text(game["chat"], message_id, text, **kwargs)
            return
        except Exception:
            # Some Bale clients/messages may not be editable; preserve playability.
            pass
    bot.send_message(game["chat"], text, **kwargs)


def handle_callback(bot,callback):
    raw=str(callback.get("data") or "")
    if not raw.startswith(PREFIX+":"): return False
    actor=callback.get("from") or callback.get("from_user") or {}; uid=str(actor.get("id","")); cbid=callback.get("id")
    p=raw.split(":")
    try:
        if p[1]=="new":
            msg={"chat":(callback.get("message") or {}).get("chat") or {},"from":actor}
            start_game(bot,msg)
            if cbid: bot.answer_callback(cbid,"بازی تازه ساخته شد.")
            return True
        game=_load(p[2])
        if not game:
            if cbid: bot.answer_callback(cbid,"این بازی دیگر فعال نیست.")
            return True
        if uid!=game["uid"]:
            if cbid: bot.answer_callback(cbid,"این صفحه فقط برای سازنده بازی است.")
            return True
        d=game["data"]
        if p[1]=="noop":
            if cbid: bot.answer_callback(cbid,"این خانه قبلاً باز شده است.")
            return True
        if p[1]=="end":
            _save(game["id"],game["chat"],uid,"ended",d)
            if cbid: bot.answer_callback(cbid,"بازی پایان یافت.")
            _update_board(bot, callback, game, "بازی پایان یافت؛ امتیازی کسر نشد.", d, finished=True)
            return True
        if p[1]!="open" or len(p)!=5: raise ValueError()
        r,c=int(p[3]),int(p[4])
        if not (0<=r<SIZE and 0<=c<SIZE): raise ValueError()
        i=r*SIZE+c
        if game["state"]!="active" or d["seen"][i]:
            if cbid: bot.answer_callback(cbid,"این خانه قابل انتخاب نیست.")
            return True
        if d["started"] is None: _place(d,i); d["started"]=time.time()
        d["seen"][i]=True
        if i in d["mines"]:
            _save(game["id"],game["chat"],uid,"lost",d)
            if cbid: bot.answer_callback(cbid,"مین پیدا شد؛ امتیازی کم نمی‌شود.")
            _update_board(bot, callback, game, "💥 این مرحله تمام شد؛ هیچ امتیازی کم نشد. دوباره تلاش کن.", d, finished=True)
            return True
        d["safe"]+=1
        if d["safe"]==20:
            elapsed=max(0,time.time()-d["started"])
            with _db() as con:
                con.execute("""INSERT INTO mg_mines_records(user_id,wins,best_seconds) VALUES(?,1,?)
                ON CONFLICT(user_id) DO UPDATE SET wins=wins+1,best_seconds=CASE WHEN best_seconds IS NULL OR excluded.best_seconds<best_seconds THEN excluded.best_seconds ELSE best_seconds END""",(uid,elapsed))
            _save(game["id"],game["chat"],uid,"won",d)
            if cbid: bot.answer_callback(cbid,"آفرین! مرحله کامل شد.")
            _update_board(bot, callback, game, f"🏆 <b>مرحله کامل شد!</b>\nزمان: {int(elapsed)} ثانیه؛ رکوردت ثبت شد.", d, finished=True, parse_mode="HTML")
            return True
        _save(game["id"],game["chat"],uid,"active",d)
        if cbid: bot.answer_callback(cbid,"خانه امن بود.")
        _update_board(bot, callback, game, f"💣 خانه امن: {d['safe']} از ۲۰", d)
        return True
    except (ValueError,IndexError,TypeError):
        if cbid: bot.answer_callback(cbid,"درخواست نامعتبر است.")
        return True