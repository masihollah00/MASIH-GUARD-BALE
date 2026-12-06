"""Optional group entry requirements and invite attribution for MASIH GUARD.

Configured join checks fail closed when Bale cannot verify membership or role.
This prevents temporary API failures from bypassing an enabled access requirement.
"""
import json
import sqlite3
import time
from datetime import datetime, timezone
from config import DB_PATH

_MEMBER_CACHE={}

def _db():
    db=sqlite3.connect(str(DB_PATH),timeout=30)
    db.row_factory=sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS mg_group_invites(
        chat_id TEXT NOT NULL, inviter_id TEXT NOT NULL, invited_id TEXT NOT NULL,
        created REAL NOT NULL, PRIMARY KEY(chat_id,invited_id))""")
    return db

def _config(chat_id):
    with _db() as db:
        row=db.execute("SELECT settings_json FROM groups WHERE chat_id=?",(str(chat_id),)).fetchone()
    if not row:return {}
    try:return json.loads(row["settings_json"] or "{}")
    except (TypeError,ValueError):return {}

def _save_config(chat_id,config):
    with _db() as db:
        db.execute("""INSERT INTO groups(chat_id,title,owner_id,settings_json,created_at)
            VALUES(?,?,?,?,?) ON CONFLICT(chat_id) DO UPDATE SET settings_json=excluded.settings_json""",
            (str(chat_id),"","",json.dumps(config,ensure_ascii=False),""))

def _is_admin(bot, chat_id, uid):
    try:
        member = bot.get_chat_member(chat_id, uid) or {}
        status = member.get("status") or member.get("role") or ""
        if isinstance(status, dict):
            status = status.get("status") or status.get("name") or status.get("role") or ""
        normalized = str(status).casefold().split(".")[-1]
        return normalized in ("creator", "owner", "administrator", "admin")
    except Exception:
        return None

def _reply(bot,chat_id,text,keyboard=None):
    kwargs={"parse_mode":"HTML"}
    if keyboard:kwargs["reply_markup"]={"inline_keyboard":keyboard}
    return bot.send_message(chat_id,text,**kwargs)

def handle_admin_command(bot,message):
    chat=message.get("chat") or {};sender=message.get("from") or {}
    if chat.get("type") not in ("group","supergroup"):return False
    text=(message.get("text") or "").strip()
    normalized=text.replace("ي","ی").replace("ك","ک")
    aliases = (
        (("تنظیم جوین ", "تنظیم عضویت اجباری "), "/setjoin "),
        (("لغو جوین", "حذف جوین", "غیرفعال کردن جوین"), "/unsetjoin"),
        (("وضعیت جوین",), "/joinstatus"),
        (("تنظیم دعوت ", "شرط دعوت "), "/setadd "),
        (("لغو دعوت", "حذف شرط دعوت", "غیرفعال کردن دعوت"), "/unsetadd"),
        (("وضعیت دعوت",), "/addstatus"),
        (("وضعیت محافظ", "وضعیت محافظ ورود"), "/guardstatus"),
    )
    for phrases, replacement in aliases:
        for phrase in phrases:
            if normalized.startswith(phrase):
                text = replacement + normalized[len(phrase):].strip()
                break
        else:
            continue
        break
    if not text.startswith("/"):return False
    parts=text.split()
    cmd=parts[0].split("@",1)[0].lower()
    if cmd not in ("/setjoin","/unsetjoin","/joinstatus","/setadd","/unsetadd","/addstatus","/guardstatus"):
        return False
    uid=sender.get("id");chat_id=chat.get("id")
    if _is_admin(bot,chat_id,uid) is not True:
        _reply(bot,chat_id,"⛔ تنظیمات محافظ فقط برای مدیر تأییدشده همین گروه است.")
        return True
    cfg=_config(chat_id)
    if cmd=="/setjoin":
        if len(parts)!=2 or not parts[1].startswith("@"):
            _reply(bot,chat_id,"فرمت: <code>/setjoin @ChannelUsername</code>")
            return True
        try:
            target=bot.get_chat(parts[1])
            if str(target.get("type","")).lower()!="channel":
                raise ValueError("not a channel")
            cfg["required_channel"]=parts[1]
            _save_config(chat_id,cfg)
            _MEMBER_CACHE.clear()
            _reply(bot,chat_id,f"✅ جوین اجباری فعال شد. اعضا باید در <b>{parts[1]}</b> عضو باشند.")
        except Exception:
            _reply(bot,chat_id,"⚠️ کانال تأیید نشد. ربات را در کانال اضافه کن و شناسه عمومی درست را بفرست.")
        return True
    if cmd=="/unsetjoin":
        cfg.pop("required_channel",None);_save_config(chat_id,cfg);_MEMBER_CACHE.clear()
        _reply(bot,chat_id,"✅ جوین اجباری غیرفعال شد.")
        return True
    if cmd=="/joinstatus":
        channel=cfg.get("required_channel")
        _reply(bot,chat_id,"جوین اجباری: "+(f"فعال — {channel}" if channel else "خاموش"))
        return True
    if cmd=="/setadd":
        if len(parts)!=2 or not parts[1].isdigit() or not 1<=int(parts[1])<=3:
            _reply(bot,chat_id,"فرمت: <code>/setadd 1</code> تا <code>/setadd 3</code>؛ حداکثر سه دعوت ثبت‌شده.")
            return True
        with _db() as db:
            db.execute("DELETE FROM mg_group_invites WHERE chat_id=?",(str(chat_id),))
        cfg["required_invites"]=int(parts[1]);_save_config(chat_id,cfg)
        _reply(bot,chat_id,"✅ شرط دعوت فعال شد. شمارش از همین لحظه از نو آغاز شد. فقط دعوت‌های ثبت‌شده از این لحظه محاسبه می‌شوند؛ اعضا را فقط با رضایت خودشان دعوت کنید.")
        return True
    if cmd=="/unsetadd":
        cfg.pop("required_invites",None);_save_config(chat_id,cfg)
        _reply(bot,chat_id,"✅ شرط دعوت غیرفعال شد.")
        return True
    if cmd in ("/addstatus","/guardstatus"):
        required=int(cfg.get("required_invites",0) or 0)
        channel=cfg.get("required_channel")
        _reply(bot,chat_id,
            "🛡 <b>وضعیت محافظ ورود</b>\n"
            f"جوین اجباری: {'فعال — '+str(channel) if channel else 'خاموش'}\n"
            f"دعوت اجباری: {'فعال — '+str(required)+' عضو' if required else 'خاموش'}\n"
            "فرمان‌ها: /setjoin, /unsetjoin, /setadd, /unsetadd")
        return True
    return False

def register_group(message):
    """Persist each group the bot observes so the owner's group picker is populated."""
    chat = message.get("chat") or {}
    if chat.get("type") not in ("group", "supergroup"):
        return False
    chat_id = chat.get("id")
    if chat_id is None:
        return False
    title = str(chat.get("title") or "").strip()
    created_at = datetime.now(timezone.utc).isoformat()
    with _db() as db:
        db.execute(
            """INSERT INTO groups(chat_id,title,owner_id,settings_json,created_at)
               VALUES(?,?,?,?,?)
               ON CONFLICT(chat_id) DO UPDATE SET
                 title=CASE WHEN excluded.title<>'' THEN excluded.title ELSE groups.title END""",
            (str(chat_id), title, "", "{}", created_at),
        )
    return True


def record_new_members(message):
    chat=message.get("chat") or {};sender=message.get("from") or {}
    chat_id=chat.get("id");inviter=sender.get("id")
    if chat.get("type") not in ("group","supergroup") or inviter is None:return
    if not int(_config(chat_id).get("required_invites",0) or 0):return
    members=message.get("new_chat_members") or []
    if not members:return
    now=time.time()
    with _db() as db:
        for member in members:
            invited=member.get("id") if isinstance(member,dict) else None
            if invited is None or str(invited)==str(inviter):continue
            db.execute("INSERT OR IGNORE INTO mg_group_invites(chat_id,inviter_id,invited_id,created) VALUES(?,?,?,?)",
                       (str(chat_id),str(inviter),str(invited),now))

def _invite_count(chat_id,uid):
    with _db() as db:
        return int(db.execute("SELECT COUNT(*) FROM mg_group_invites WHERE chat_id=? AND inviter_id=?",
                              (str(chat_id),str(uid))).fetchone()[0])

def check_member_access(bot,message):
    """Return True when the user is blocked by a configured entry requirement."""
    chat=message.get("chat") or {};sender=message.get("from") or {}
    if chat.get("type") not in ("group","supergroup"):return False
    uid=sender.get("id");chat_id=chat.get("id")
    if uid is None or chat_id is None:return False
    cfg=_config(chat_id)
    channel=cfg.get("required_channel")
    required=int(cfg.get("required_invites",0) or 0)
    if not channel and not required:return False
    admin=_is_admin(bot,chat_id,uid)
    if admin is True:return False
    # An unverified role must not bypass a configured entry requirement.
    if admin is None:
        _reply(bot,chat_id,"⚠️ در حال حاضر امکان تأیید نقش شما از طریق بله وجود ندارد. برای جلوگیری از دور زدن شرط عضویت، دسترسی موقتاً متوقف شد؛ چند لحظه دیگر دوباره تلاش کنید.")
        return True
    if channel:
        key=(str(channel),str(uid));now=time.monotonic()
        cached=_MEMBER_CACHE.get(key)
        member=None
        if cached and cached[0]>now:member=cached[1]
        else:
            try:
                result=bot.get_chat_member(channel,uid) or {}
                status=str(result.get("status") or result.get("role") or "").casefold().split(".")[-1]
                member=status in ("member","administrator","admin","creator","owner") or bool(result.get("is_member"))
                _MEMBER_CACHE[key]=(now+45,member)
            except Exception:
                _reply(bot,chat_id,"⚠️ بررسی عضویت در کانال موقتاً از طریق بله ممکن نیست. شرط عضویت غیرفعال نشده؛ لطفاً کمی بعد دوباره تلاش کنید.")
                return True
        if not member:
            _reply(bot,chat_id,"🔐 برای استفاده از امکانات این گروه، ابتدا در کانال اعلام‌شده عضو شو و سپس دوباره پیام بده.",
                   [[{"text":"📢 عضویت در کانال","url":f"https://ble.ir/{str(channel).lstrip('@')}"}]])
            return True
    if required:
        count=_invite_count(chat_id,uid)
        if count<required:
            _reply(bot,chat_id,f"👥 برای استفاده از امکانات این گروه باید {required-count} دعوت دیگر ثبت شود. فقط افرادی را دعوت کن که خودشان مایل به عضویت هستند.")
            return True
    return False
