"""Extended playable games: Hokm, pantomime, collaborative pixel drawing and Name-Family."""
import json
import random
import sqlite3
import time
import uuid
import html
from config import DB_PATH

SUITS = {"S":"♠️", "H":"♥️", "D":"♦️", "C":"♣️"}
RANKS = {2:"۲",3:"۳",4:"۴",5:"۵",6:"۶",7:"۷",8:"۸",9:"۹",10:"۱۰",11:"سرباز",12:"بی‌بی",13:"شاه",14:"آس"}
PANTO_WORDS = ["دوچرخه","آشپزی","دندان‌پزشک","بسکتبال","باران","عکاسی","هواپیما","کتابخانه","شنا","ربات"]
FAMILIES = ("اسم","فامیل","شهر","غذا","حیوان")

def _db():
    db=sqlite3.connect(str(DB_PATH),timeout=30)
    db.row_factory=sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS mg_extended_games(
        game_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, kind TEXT NOT NULL,
        state TEXT NOT NULL, data TEXT NOT NULL, updated REAL NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_mgx_chat ON mg_extended_games(chat_id,state)")
    return db

def _save(gid, chat, kind, state, data):
    with _db() as db:
        db.execute("""INSERT INTO mg_extended_games VALUES(?,?,?,?,?,?)
        ON CONFLICT(game_id) DO UPDATE SET state=excluded.state,data=excluded.data,updated=excluded.updated""",
        (gid,str(chat),kind,state,json.dumps(data,ensure_ascii=False),time.time()))

def _get(gid):
    with _db() as db: row=db.execute("SELECT * FROM mg_extended_games WHERE game_id=?",(gid,)).fetchone()
    if not row:return None
    d=dict(row);d["data"]=json.loads(d["data"]);return d

def _active(chat, kind=None):
    with _db() as db:
        if kind: row=db.execute("SELECT * FROM mg_extended_games WHERE chat_id=? AND kind=? AND state IN ('active','lobby') ORDER BY updated DESC LIMIT 1",(str(chat),kind)).fetchone()
        else: row=db.execute("SELECT * FROM mg_extended_games WHERE chat_id=? AND state IN ('active','lobby') ORDER BY updated DESC LIMIT 1",(str(chat),)).fetchone()
    if not row:return None
    d=dict(row);d["data"]=json.loads(d["data"]);return d

def _send(bot,chat,text,rows=None):
    kw={"parse_mode":"HTML"}
    if rows:kw["reply_markup"]={"inline_keyboard":rows}
    return bot.send_message(chat,text,**kw)

def _btn(text,data):return {"text":text,"callback_data":data}

def menu():
    return ("🎮 <b>مرکز بازی‌های گروهی پیشرفته</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "چهار تجربه گروهی با روند مشخص، نوبت‌بندی و ثبت نتیجه در دسترس است. "
            "برای مشاهده جزئیات و ایجاد اتاق، بازی دلخواه را انتخاب کنید.\n"
            "<i>تمام بازی‌ها صرفاً سرگرمی هستند و فاقد شرط‌بندی یا پرداخت مالی‌اند.</i>")

def keyboard():
    return [
        [_btn("🃏 حکم چهار نفره","xg:start:hokm"),_btn("🎭 پانتومیم","xg:start:panto")],
        [_btn("🎨 نقاشی پیکسلی","xg:start:draw"),_btn("📝 اسم‌وفامیل","xg:start:family")],
        [_btn("🔙 بازگشت به بازی‌ها","mg:games")]
    ]

def start_game(bot,message):
    chat=message.get("chat") or {}; sender=message.get("from") or {}
    chat_id=chat.get("id");uid=str(sender.get("id",""))
    if chat.get("type") not in ("group","supergroup"):
        _send(bot,chat_id,"🎮 این بازی‌ها به‌صورت گروهی اجرا می‌شوند. لطفاً از داخل گروه موردنظر، اتاق بازی را ایجاد کنید.");return True
    text=(message.get("text") or "").strip().casefold()
    triggers={"حکم":"hokm","شروع حکم":"hokm","پانتومیم":"panto","شروع پانتومیم":"panto","نقاشی":"draw","نقاشی گروهی":"draw","اسم فامیل":"family","اسم‌وفامیل":"family","اسم و فامیل":"family"}
    kind=triggers.get(text)
    if not kind:return False
    from moderation_service import ensure_group_trial
    if not ensure_group_trial(bot,message):return True
    from games import _active as _base_active
    from advanced_board_games import _active as _board_active
    from battleship_game import _active as _battleship_active
    from chess_game import _active as _chess_active
    from mafia_engine import _active_for_chat as _mafia_active
    if _active(chat_id) or _base_active(chat_id) or _board_active(chat_id) or _battleship_active(chat_id) or _chess_active(chat_id) or _mafia_active(chat_id):
        _send(bot,chat_id,"⚠️ در حال حاضر بازی دیگری در این گروه فعال است. پس از پایان یا لغو آن، امکان ایجاد اتاق جدید فراهم می‌شود.");return True
    gid=uuid.uuid4().hex[:8]
    name=sender.get("first_name") or sender.get("username") or "بازیکن"
    if kind=="panto":
        word=random.choice(PANTO_WORDS)
        _save(gid,chat_id,kind,"active",{"host":uid,"word":word,"guessed":False})
        try:
            _send(bot,uid,"🎭 <b>واژه محرمانه پانتومیم شما:</b> "+html.escape(word)+"\nبدون گفتن یا نوشتن واژه، آن را با حرکت اجرا کنید تا اعضای گروه حدس بزنند.")
        except Exception:
            _save(gid,chat_id,kind,"finished",{"host":uid,"word":word,"guessed":False})
            _send(bot,chat_id,"برای دریافت واژه محرمانه، برگزارکننده باید ابتدا در گفت‌وگوی خصوصی ربات فرمان «شروع» را بفرستد.");return True
        _send(bot,chat_id,"🎭 <b>پانتومیم آغاز شد</b>\nواژه محرمانه برای برگزارکننده ارسال شده است. اعضای گروه می‌توانند حدس‌های خود را در همین گفت‌وگو ثبت کنند.")
    elif kind=="family":
        _save(gid,chat_id,kind,"active",{"host":uid,"letter":random.choice("سمرنکبپدآا"),"answers":{},"round":1})
        g=_get(gid)["data"]
        _send(bot,chat_id,f"📝 <b>اسم‌وفامیل شروع شد!</b>\nحرف این دور: <b>{g['letter']}</b>\nهر بازیکن پاسخ خود را در یک پیام و با این الگو ارسال کند:\n<code>اسم: ... | فامیل: ... | شهر: ... | غذا: ... | حیوان: ...</code>\nبرای پایان و امتیازدهی: <code>پایان اسم‌وفامیل</code>")
    elif kind=="draw":
        data={"artist":uid,"artist_name":name,"cells":[0]*25}
        _save(gid,chat_id,kind,"active",data)
        rows=[[ _btn("▫️",f"xg:pixel:{gid}:{i}") for i in range(r*5,r*5+5)] for r in range(5)]
        rows.append([_btn("🧽 پاک‌کردن","xg:clear:"+gid),_btn("✅ پایان نقاشی","xg:finishdraw:"+gid)])
        _send(bot,chat_id,"🎨 <b>بوم نقاشی ۵×۵</b>\nفقط برگزارکننده می‌تواند خانه‌ها را تغییر دهد. برای رنگ‌آمیزی، خانه‌های موردنظر را انتخاب کنید.",rows)
    elif kind=="hokm":
        _save(gid,chat_id,kind,"lobby",{"players":[{"id":uid,"name":name}],"creator":uid,"hands":{},"trump":None,"trick":[],"tricks":[0,0],"turn":0,"round":1})
        _send(bot,chat_id,"🃏 <b>اتاق حکم چهار‌نفره ایجاد شد</b>\nبرای آغاز دست، حضور چهار بازیکن ضروری است. بازیکنان از طریق دکمه زیر به اتاق بپیوندند.",[[_btn("➕ پیوستن به حکم","xg:hkjoin:"+gid)]])
    return True

def _family_finish(bot,game):
    d=game["data"];answers=d["answers"];seen={f:{} for f in FAMILIES};scores={}
    for uid,entry in answers.items():
        scores[uid]=0
        for field in FAMILIES:
            val=entry.get(field,"").strip()
            if val:
                key=val.casefold()
                seen[field][key]=seen[field].get(key,0)+1
    for uid,entry in answers.items():
        for field in FAMILIES:
            val=entry.get(field,"").strip()
            if val:scores[uid]+=5 if seen[field][val.casefold()]>1 else 10
    lines=["🏁 <b>نتیجه اسم‌وفامیل</b>"]
    for uid,score in sorted(scores.items(),key=lambda x:x[1],reverse=True):
        lines.append(f"• <code>{html.escape(uid)}</code> — <b>{score}</b> امتیاز")
    _save(game["game_id"],game["chat_id"],"family","finished",d)
    if scores:
        top = max(scores.values())
        winners = [uid for uid, score in scores.items() if score == top]
        players = [{"id": uid, "name": uid} for uid in scores]
        from game_hub_service import record_match
        record_match(game["game_id"], "family", game["chat_id"], players, winners)
    _send(bot,game["chat_id"],"\n".join(lines) if answers else "این دور پاسخی ثبت نکرده بود.")

def handle_message(bot,message):
    chat=message.get("chat") or {};sender=message.get("from") or {}
    chat_id=chat.get("id");uid=str(sender.get("id",""));text=(message.get("text") or "").strip()
    if chat.get("type") not in ("group","supergroup") or not text:return False
    game=_active(chat_id)
    if not game:return start_game(bot,message)
    d=game["data"]
    if game["kind"]=="panto" and not d.get("guessed") and text.casefold()==d["word"].casefold():
        d["guessed"]=True;_save(game["game_id"],chat_id,"panto","finished",d)
        from game_hub_service import record_match
        players = [{"id": str(d["host"]), "name": "برگزارکننده"}, {"id": uid, "name": str(sender.get("first_name") or "برنده")}]
        record_match(game["game_id"], "panto", chat_id, players, [uid])
        _send(bot,chat_id,f"🏆 درست حدس زدی! کلمه «{html.escape(d['word'])}» بود.")
        return True
    if game["kind"]=="family":
        if text.casefold() in ("پایان اسم‌وفامیل","پایان اسم فامیل","پایان اسم و فامیل"):
            if uid!=str(d["host"]):_send(bot,chat_id,"پایان‌دادن به دور فقط در اختیار برگزارکننده است.");return True
            _family_finish(bot,game);return True
        if uid in d["answers"]:_send(bot,chat_id,"پاسخ شما برای این دور قبلاً ثبت شده است.");return True
        fields={}
        for part in text.split("|"):
            if ":" in part:
                k,v=part.split(":",1);k=k.strip()
                if k in FAMILIES:fields[k]=v.strip()
        if not fields:return False
        letter=d["letter"]
        valid={k:v for k,v in fields.items() if v and v[0]==letter}
        if not valid:_send(bot,chat_id,f"همه پاسخ‌ها باید با حرف «{letter}» شروع شوند.");return True
        d["answers"][uid]=valid;_save(game["game_id"],chat_id,"family","active",d)
        _send(bot,chat_id,"✅ پاسخ‌ها ثبت شد. برای هر پاسخ معتبر، ۵ یا ۱۰ امتیاز در نظر گرفته می‌شود.")
        return True
    return False

def _card_label(card):
    suit,rank=card[0],int(card[1:])
    return SUITS[suit]+RANKS[rank]

def _hokm_start(bot,game):
    d=game["data"]
    # Confirm private delivery to every player before distributing hidden cards.
    unavailable=[]
    for p in d["players"]:
        try:
            _send(bot,p["id"],"🃏 گفت‌وگوی خصوصی حکم آماده است؛ پس از تکمیل بررسی بازیکنان، کارت‌ها برای شما فرستاده می‌شوند.")
        except Exception:
            unavailable.append(p.get("name") or p["id"])
    if unavailable:
        _save(game["game_id"],game["chat_id"],"hokm","paused",d)
        names=", ".join(html.escape(str(x)) for x in unavailable)
        _send(bot,game["chat_id"],"⛔ بازی حکم شروع نشد؛ گفت‌وگوی خصوصی این بازیکنان در دسترس نیست: "+names+". همه بازیکنان باید ابتدا در گفت‌وگوی خصوصی ربات فرمان «شروع» را بفرستند؛ سپس اتاق بازی را دوباره بسازید.")
        return
    deck=[s+str(r) for s in SUITS for r in range(2,15)]
    random.shuffle(deck)
    d["hands"]={p["id"]:deck[i*13:(i+1)*13] for i,p in enumerate(d["players"])}
    d["trump"]=None;d["trick"]=[];d["tricks"]=[0,0];d["turn"]=0;d["trick_no"]=0
    _save(game["game_id"],game["chat_id"],"hokm","active",d)
    rows=[[_btn(SUITS[s],f"xg:trump:{game['game_id']}:{s}") for s in SUITS]]
    _send(bot,d["creator"],"🃏 کارت‌ها پخش شد. خال حکم را انتخاب کن.",rows)
    try:
        for p in d["players"]:
            cards="  ".join(_card_label(card) for card in d["hands"][p["id"]])
            _send(bot,p["id"],f"🃏 <b>دست تو در حکم</b>\\n{cards}\\nپس از تعیین حکم، نوبت بازی تو اعلام می‌شود.")
    except Exception:
        d["hands"]={}
        _save(game["game_id"],game["chat_id"],"hokm","paused",d)
        _send(bot,game["chat_id"],"⚠️ توزیع محرمانه کارت‌ها برای همه بازیکنان تکمیل نشد؛ برای جلوگیری از ناهماهنگی، این دست متوقف شد. لطفاً دست تازه‌ای آغاز کنید.")

def _hokm_rows(game,uid):
    d=game["data"];hand=d["hands"].get(uid,[])
    lead=d["trick"][0]["card"][0] if d["trick"] else None
    must=[c for c in hand if c[0]==lead] if lead else []
    playable=must or hand
    return [[_btn(_card_label(c),f"xg:hkcard:{game['game_id']}:{c}")] for c in playable]

def _hokm_turn(bot,game):
    d=game["data"];p=d["players"][d["turn"]]
    _send(bot,p["id"],f"🃏 نوبت توست؛ کارت انتخاب کن. خال حکم: {SUITS[d['trump']]}",_hokm_rows(game,p["id"]))
    _send(bot,game["chat_id"],f"🃏 نوبت بازی: <b>{html.escape(p['name'])}</b> | کارت‌های بازی‌شده: {len(d['trick'])}/4")

def _card_power(card,lead,trump):
    suit,rank=card[0],int(card[1:])
    if suit==trump:return (2,rank)
    if suit==lead:return (1,rank)
    return (0,rank)

def handle_callback(bot,callback):
    data=str(callback.get("data") or "")
    if not data.startswith("xg:"):return False
    actor=callback.get("from") or {};uid=str(actor.get("id",""));parts=data.split(":")
    try:bot.answer_callback(callback.get("id"),"ثبت شد")
    except Exception:pass
    action=parts[1] if len(parts)>1 else ""
    if action=="start":
        chat=(callback.get("message") or {}).get("chat") or {}
        mapping={"hokm":"حکم","panto":"پانتومیم","draw":"نقاشی","family":"اسم‌وفامیل"}
        if chat.get("type") not in ("group","supergroup"):
            _send(bot,chat.get("id"),"بازی را از داخل گروه انتخاب کن.");return True
        return start_game(bot,{"chat":chat,"from":actor,"text":mapping.get(parts[2],"")})
    gid=parts[2] if len(parts)>2 else "";game=_get(gid)
    if not game:return True
    d=game["data"];chat=game["chat_id"]
    if action=="pixel" and game["kind"]=="draw" and game["state"]=="active":
        if uid!=str(d["artist"]):return True
        i=int(parts[3])
        if not 0<=i<25:return True
        d["cells"][i]=1-d["cells"][i];_save(gid,chat,"draw","active",d)
        rows=[[_btn("🟦" if d["cells"][i] else "▫️",f"xg:pixel:{gid}:{i}") for i in range(r*5,r*5+5)] for r in range(5)]
        rows.append([_btn("🧽 پاک‌کردن","xg:clear:"+gid),_btn("✅ پایان نقاشی","xg:finishdraw:"+gid)])
        _send(bot,chat,"🎨 <b>بوم نقاشی</b>\n"+ "\n".join("".join("🟦" if d["cells"][r*5+c] else "▫️" for c in range(5)) for r in range(5)),rows);return True
    if action=="clear" and game["kind"]=="draw" and uid==str(d["artist"]):
        d["cells"]=[0]*25;_save(gid,chat,"draw","active",d)
        rows=[[_btn("▫️",f"xg:pixel:{gid}:{i}") for i in range(r*5,r*5+5)] for r in range(5)]
        rows.append([_btn("🧽 پاک‌کردن","xg:clear:"+gid),_btn("✅ پایان نقاشی","xg:finishdraw:"+gid)])
        _send(bot,chat,"بوم پاک شد.",rows);return True
    if action=="finishdraw" and game["kind"]=="draw" and uid==str(d["artist"]):
        _save(gid,chat,"draw","finished",d)
        art="\n".join("".join("🟦" if d["cells"][r*5+c] else "▫️" for c in range(5)) for r in range(5))
        _send(bot,chat,f"🎨 <b>نقاشی {html.escape(d['artist_name'])}</b>\n{art}");return True
    if action=="hkjoin" and game["kind"]=="hokm" and game["state"]=="lobby":
        if any(p["id"]==uid for p in d["players"]) or len(d["players"])>=4:return True
        try:_send(bot,uid,"برای دریافت کارت‌ها، گفت‌وگوی خصوصی ربات را باز کنید و اگر نخستین بار است، فرمان «شروع» را بفرستید.")
        except Exception:_send(bot,chat,"ابتدا هر چهار بازیکن باید در گفت‌وگوی خصوصی ربات فرمان «شروع» را بفرستند.");return True
        d["players"].append({"id":uid,"name":actor.get("first_name") or "بازیکن"})
        _save(gid,chat,"hokm","lobby",d)
        _send(bot,chat,f"🃏 بازیکن ثبت شد: {len(d['players'])}/4")
        if len(d["players"])==4:_hokm_start(bot,game)
        return True
    if action=="trump" and game["kind"]=="hokm" and uid==str(d["creator"]) and game["state"]=="active" and not d["trump"]:
        suit=parts[3]
        if suit not in SUITS:return True
        d["trump"]=suit;_save(gid,chat,"hokm","active",d);_send(bot,chat,f"حکم انتخاب شد: {SUITS[suit]}");_hokm_turn(bot,game);return True
    if action=="hkcard" and game["kind"]=="hokm" and game["state"]=="active" and d["trump"]:
        if uid!=d["players"][d["turn"]]["id"]:return True
        card=parts[3]
        hand=d["hands"].get(uid,[])
        if card not in hand:return True
        lead=d["trick"][0]["card"][0] if d["trick"] else None
        if lead and any(c[0]==lead for c in hand) and card[0]!=lead:
            _send(bot,uid,"باید از همان خالی که دست با آن آغاز شده است کارت بازی کنید.");return True
        hand.remove(card);d["trick"].append({"uid":uid,"card":card})
        if len(d["trick"])<4:
            d["turn"]=(d["turn"]+1)%4;_save(gid,chat,"hokm","active",d);_hokm_turn(bot,game);return True
        lead=d["trick"][0]["card"][0]
        winner=max(range(4),key=lambda i:_card_power(d["trick"][i]["card"],lead,d["trump"]))
        winner_uid=d["trick"][winner]["uid"];winner_index=next(i for i,p in enumerate(d["players"]) if p["id"]==winner_uid)
        d["tricks"][winner_index%2]+=1
        played=" | ".join(_card_label(x["card"]) for x in d["trick"])
        _send(bot,chat,f"🃏 {played}\n🏆 این دست را <b>{html.escape(d['players'][winner_index]['name'])}</b> برد.")
        d["trick"]=[];d["turn"]=winner_index;d["trick_no"]+=1
        if d["trick_no"]>=13:
            winner_team=0 if d["tricks"][0]>d["tricks"][1] else 1
            _save(gid,chat,"hokm","finished",d)
            from game_hub_service import record_match
            winners = [p["id"] for i, p in enumerate(d["players"]) if i % 2 == winner_team]
            record_match(gid, "hokm", chat, d["players"], winners)
            _send(bot,chat,f"🏁 <b>پایان دست حکم</b>\nتیم زوج: {d['tricks'][0]} دست\nتیم فرد: {d['tricks'][1]} دست\nبرنده: تیم {'زوج' if winner_team==0 else 'فرد'}")
        else:
            _save(gid,chat,"hokm","active",d);_hokm_turn(bot,game)
        return True
    return True
