"""Four additional persistent party games for MASIH GUARD BALE."""
import json
import random
import sqlite3
import time
import uuid
from config import DB_PATH

QUESTIONS = [
    ("کدام عنصر نماد شیمیایی Fe دارد؟", ["آهن", "نقره", "مس", "طلا"], 0),
    ("کدام اقیانوس از همه بزرگ‌تر است؟", ["هند", "اطلس", "آرام", "منجمد شمالی"], 2),
    ("عدد بعدی در دنباله ۲، ۴، ۸، ۱۶ چیست؟", ["۲۰", "۲۴", "۳۲", "۳۶"], 2),
    ("کدام زبان برای ساختار صفحات وب استفاده می‌شود؟", ["HTML", "SQL", "Bash", "C"], 0),
    ("کدام سیاره بیشترین قمر شناخته‌شده را در داده‌های فعلی دارد؟", ["زمین", "زحل", "عطارد", "زهره"], 1),
]
COMMANDS = {
    "connect4": "چهاردرخط",
    "rps": "سنگ کاغذ قیچی گروهی",
    "quizbattle": "چالش دانستنی",
    "memory": "چالش حافظه",
}

def _db():
    con=sqlite3.connect(str(DB_PATH),timeout=30)
    con.row_factory=sqlite3.Row
    con.execute("""CREATE TABLE IF NOT EXISTS mg_party_games(
      game_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, kind TEXT NOT NULL,
      state TEXT NOT NULL, data TEXT NOT NULL, updated REAL NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_party_active ON mg_party_games(chat_id,state)")
    return con

def _save(gid,chat,kind,state,data):
    with _db() as con:
        con.execute("""INSERT INTO mg_party_games VALUES(?,?,?,?,?,?)
        ON CONFLICT(game_id) DO UPDATE SET state=excluded.state,data=excluded.data,updated=excluded.updated""",
          (gid,str(chat),kind,state,json.dumps(data,ensure_ascii=False),time.time()))

def _get(gid):
    with _db() as con: row=con.execute("SELECT * FROM mg_party_games WHERE game_id=?",(gid,)).fetchone()
    if not row:return None
    d=dict(row);d["data"]=json.loads(d["data"]);return d

def _active(chat):
    with _db() as con: row=con.execute("SELECT * FROM mg_party_games WHERE chat_id=? AND state IN ('lobby','active') ORDER BY updated DESC LIMIT 1",(str(chat),)).fetchone()
    if not row:return None
    d=dict(row);d["data"]=json.loads(d["data"]);return d

def _btn(label,data): return {"text":label,"callback_data":data}
def _send(bot,chat,text,rows=None):
    kw={"parse_mode":"HTML"}
    if rows:kw["reply_markup"]={"inline_keyboard":rows}
    return bot.send_message(chat,text,**kw)

def start_game(bot,message):
    chat=message.get("chat") or {}; user=message.get("from") or {}
    chat_id=chat.get("id"); uid=str(user.get("id",""))
    if chat.get("type") not in ("group","supergroup"): return False
    command=(message.get("text") or "").strip().casefold()
    kind=next((k for k,v in COMMANDS.items() if command==v.casefold()),None)
    if not kind:return False
    from moderation_service import ensure_group_trial
    if not ensure_group_trial(bot,message):return True
    from games import _active as base_active
    from extended_games import _active as ext_active
    if base_active(chat_id) or ext_active(chat_id) or _active(chat_id):
        _send(bot,chat_id,"⚠️ یک بازی در این گروه فعال است؛ ابتدا آن را تمام کنید.")
        return True
    gid=uuid.uuid4().hex[:8]
    name=user.get("first_name") or user.get("username") or "بازیکن"
    if kind=="connect4":
        data={"players":[{"id":uid,"name":name}],"board":[0]*42,"turn":0}
        _save(gid,chat_id,kind,"lobby",data)
        _send(bot,chat_id,"🔴 <b>اتاق چهاردرخط ساخته شد</b>\nبازیکن دوم وارد شود؛ سپس نوبتی مهره‌ها را در ستون‌ها بیندازید.",[[_btn("➕ پیوستن بازیکن دوم","pg:join:"+gid)]])
    elif kind=="rps":
        data={"players":[{"id":uid,"name":name}],"choices":{},"scores":{},"round":1}
        _save(gid,chat_id,kind,"lobby",data)
        _send(bot,chat_id,"✊ <b>لیگ سنگ، کاغذ، قیچی</b>\nبازیکنان وارد شوند؛ با حداقل دو نفر دور اول آغاز می‌شود.",[[_btn("➕ پیوستن","pg:rjoin:"+gid),_btn("▶️ شروع دور","pg:rstart:"+gid)]])
    elif kind=="quizbattle":
        q=random.choice(QUESTIONS)
        data={"question":q[0],"options":q[1],"answer":q[2],"answered":[],"scores":{},"round":1}
        _save(gid,chat_id,kind,"active",data)
        rows=[[_btn(v,f"pg:qa:{gid}:{i}")] for i,v in enumerate(q[1])]
        _send(bot,chat_id,"⚡ <b>چالش دانستنی سرعتی</b>\nاولین پاسخ درست امتیاز می‌گیرد.\n\n"+q[0],rows)
    elif kind=="memory":
        seq=[random.randrange(9) for _ in range(5)]
        data={"sequence":seq,"step":0,"scores":{},"board":["▫️"]*9}
        _save(gid,chat_id,kind,"active",data)
        rows=[[_btn("▫️",f"pg:mem:{gid}:{i}") for i in range(r*3,r*3+3)] for r in range(3)]
        try:
            _send(bot,uid,"🧩 <b>الگوی محرمانه حافظه</b>\\nاین ترتیب را به خاطر بسپار: "+ " ← ".join(str(x+1) for x in seq)+"\\nحالا به گروه برگرد و خانه‌ها را به همان ترتیب انتخاب کن.")
        except Exception:
            _save(gid,chat_id,kind,"finished",data)
            _send(bot,chat_id,"برای بازی حافظه، بازیکن شروع‌کننده باید ابتدا در پیوی ربات /start را بزند.")
            return True
        _send(bot,chat_id,"🧩 <b>چالش حافظه شروع شد!</b> بازیکن آغازکننده الگوی محرمانه را در پیوی دریافت کرد. از دکمه‌های زیر برای ثبت توالی استفاده کنید.",rows)
    return True

def _c4_result(board, mark):
    for r in range(6):
        for c in range(7):
            if board[r*7+c]!=mark:continue
            for dr,dc in ((0,1),(1,0),(1,1),(1,-1)):
                cells=[]
                for k in range(4):
                    rr,cc=r+dr*k,c+dc*k
                    if 0<=rr<6 and 0<=cc<7:cells.append(board[rr*7+cc])
                if len(cells)==4 and all(x==mark for x in cells):return True
    return False

def handle_callback(bot,callback):
    raw=str(callback.get("data") or "")
    if not raw.startswith("pg:"):return False
    actor=callback.get("from") or {};uid=str(actor.get("id",""));parts=raw.split(":")
    try:bot.answer_callback(callback.get("id"),"ثبت شد")
    except Exception:pass
    if len(parts)<3:return True
    action,gid=parts[1],parts[2]; game=_get(gid)
    if not game:return True
    d=game["data"];chat=game["chat_id"];kind=game["kind"]
    if game["state"] not in ("active","lobby"):return True
    if action in ("join","rjoin"):
        if kind not in ("connect4","rps") or any(p["id"]==uid for p in d["players"]):return True
        if (kind=="connect4" and len(d["players"])>=2) or (kind=="rps" and len(d["players"])>=12):return True
        d["players"].append({"id":uid,"name":actor.get("first_name") or "بازیکن"})
        new_state = "active" if kind=="connect4" and len(d["players"])==2 else "lobby"
        _save(gid,chat,kind,new_state,d)
        _send(bot,chat,f"✅ بازیکن وارد شد: <b>{len(d['players'])}</b>" + ("\\n🔴 بازی چهاردرخط آغاز شد؛ بازیکن اول ستون را انتخاب کند." if new_state=="active" else ""))
        if new_state=="active":
            rows=[[_btn("▫️",f"pg:drop:{gid}:{col}") for col in range(7)] for _ in range(6)]
            _send(bot,chat,"🔴 صفحه چهاردرخط — نوبت "+d["players"][0]["name"],rows)
        return True
    if action=="rstart" and kind=="rps":
        if len(d["players"])<2:return True
        d["choices"]={}
        _save(gid,chat,kind,"active",d)
        rows=[[_btn("✊ سنگ","pg:rc:"+gid+":rock"),_btn("📄 کاغذ","pg:rc:"+gid+":paper"),_btn("✂️ قیچی","pg:rc:"+gid+":scissors")]]
        for p in d["players"]:_send(bot,p["id"],"انتخاب محرمانه دور "+str(d["round"])+" لیگ سنگ‌کاغذقیچی:",rows)
        _send(bot,chat,"🎮 دور "+str(d["round"])+" آغاز شد؛ انتخاب‌ها در پیوی ثبت می‌شوند.")
        return True
    if action=="rc" and kind=="rps":
        choice=parts[3] if len(parts)>3 else ""
        if choice not in ("rock","paper","scissors") or uid not in [p["id"] for p in d["players"]] or uid in d["choices"]:return True
        d["choices"][uid]=choice
        if len(d["choices"])==len(d["players"]):
            beats={"rock":"scissors","paper":"rock","scissors":"paper"}
            counts={}
            for a in d["choices"].values():counts[a]=counts.get(a,0)+1
            if len(counts)==1 or len(counts)==3:result="این دور مساوی شد."
            else:
                winning=next((a for a in counts if any(beats[a]==b for b in counts)),None)
                winners=[p for p in d["players"] if d["choices"].get(p["id"])==winning]
                for p in winners:d["scores"][p["id"]]=d["scores"].get(p["id"],0)+1
                result="برنده دور: "+", ".join(p["name"] for p in winners)
            d["round"]+=1;d["choices"]={}
            if d["round"]>3:
                _save(gid,chat,kind,"finished",d)
                ranking=sorted(d["players"],key=lambda p:d["scores"].get(p["id"],0),reverse=True)
                _send(bot,chat,"🏆 <b>پایان لیگ</b>\n"+ "\n".join(f"{i+1}. {p['name']} — {d['scores'].get(p['id'],0)} امتیاز" for i,p in enumerate(ranking)))
            else:
                _save(gid,chat,kind,"active",d)
                _send(bot,chat,result+"\nدور بعدی را از پنل شروع کنید.",[[_btn("▶️ دور بعد","pg:rnext:"+gid)]])
        else:_save(gid,chat,kind,"active",d)
        return True
    if action=="rnext" and kind=="rps":
        d["choices"]={};_save(gid,chat,kind,"active",d)
        rows=[[_btn("✊ سنگ","pg:rc:"+gid+":rock"),_btn("📄 کاغذ","pg:rc:"+gid+":paper"),_btn("✂️ قیچی","pg:rc:"+gid+":scissors")]]
        for p in d["players"]:_send(bot,p["id"],"انتخاب محرمانه دور "+str(d["round"])+" لیگ:",rows)
        return True
    if action=="drop" and kind=="connect4":
        if game["state"]!="active" or len(d["players"])!=2 or uid!=d["players"][d["turn"]]["id"]:return True
        try:col=int(parts[3])
        except Exception:return True
        if not 0<=col<7:return True
        row=next((r for r in range(5,-1,-1) if d["board"][r*7+col]==0),None)
        if row is None:return True
        mark=d["turn"]+1;d["board"][row*7+col]=mark
        win=_c4_result(d["board"],mark);full=all(d["board"])
        rows=[[_btn("🔴" if v==1 else "🟡" if v==2 else "▫️",f"pg:drop:{gid}:{c}") for c,v in enumerate(d["board"][r*7:r*7+7])] for r in range(6)]
        if win or full:
            _save(gid,chat,kind,"finished",d)
            _send(bot,chat,("🏆 برنده: "+d["players"][d["turn"]]["name"]) if win else "🤝 چهاردرخط مساوی شد.",rows)
        else:
            d["turn"]=1-d["turn"];_save(gid,chat,kind,"active",d)
            _send(bot,chat,"🔴 نوبت "+d["players"][d["turn"]]["name"],rows)
        return True
    if action=="qa" and kind=="quizbattle":
        if uid in d["answered"]:return True
        try:ans=int(parts[3])
        except Exception:return True
        d["answered"].append(uid)
        if ans==d["answer"]:
            d["scores"][uid]=d["scores"].get(uid,0)+1
            _save(gid,chat,kind,"finished",d)
            _send(bot,chat,"🏆 پاسخ درست! بازیکن "+(actor.get("first_name") or "برنده")+" امتیاز این دور را گرفت.")
        else:
            _save(gid,chat,kind,"active",d)
            _send(bot,chat,"❌ پاسخ این بازیکن درست نبود؛ دیگران هنوز می‌توانند پاسخ دهند.")
        return True
    if action=="mem" and kind=="memory":
        try:cell=int(parts[3])
        except Exception:return True
        if not 0<=cell<9:return True
        d.setdefault("attempts",{})
        progress=d["attempts"].get(uid,[])
        seq=d["sequence"]
        if len(progress)>=len(seq):return True
        progress.append(cell);d["attempts"][uid]=progress
        if cell!=seq[len(progress)-1]:
            d["scores"][uid]=max(0,len(progress)-1)
            d["attempts"][uid]=[]
            _save(gid,chat,kind,"active",d)
            _send(bot,uid,"🧩 نوبتت تمام شد؛ رکوردت: "+str(d["scores"][uid])+" از "+str(len(seq)))
        elif len(progress)==len(seq):
            d["scores"][uid]=len(seq);d["attempts"][uid]=[]
            _save(gid,chat,kind,"active",d)
            _send(bot,uid,"🏆 الگو را کامل کردی! رکورد: "+str(len(seq))+"/"+str(len(seq)))
        else:
            _save(gid,chat,kind,"active",d)
            _send(bot,uid,"✅ درست بود؛ مرحله بعد را انتخاب کن.")
        return True
    return True
