"""Advanced group engagement, moderation casework and admin analytics."""
import html
import re
from datetime import datetime, timedelta, timezone
from database import connect, get_group_settings, set_group_settings, log_action
from moderation_service import is_group_admin

GROUP_TYPES = {"group", "supergroup"}

def _ensure():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mg_group_warnings(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            user_id TEXT NOT NULL, actor_id TEXT NOT NULL, reason TEXT NOT NULL,
            created_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1)""")
        db.execute("""CREATE TABLE IF NOT EXISTS mg_group_appeals(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            warning_id INTEGER, user_id TEXT NOT NULL, body TEXT NOT NULL,
            created_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
            reviewed_by TEXT NOT NULL DEFAULT '')""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_mg_warn_chat_user ON mg_group_warnings(chat_id,user_id,active)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_mg_appeal_chat_status ON mg_group_appeals(chat_id,status)")

def _norm(s):
    return " ".join(str(s or "").replace("ي","ی").replace("ك","ک").split()).strip()

def _admin(bot, chat_id, uid):
    return uid is not None and is_group_admin(bot, chat_id, uid) is True

def _send(bot, chat_id, text):
    bot.send_message(chat_id, text, parse_mode="HTML")

def _period_counts(chat_id, since):
    with connect() as db:
        return db.execute("""SELECT user_id,COUNT(*) AS n FROM mg_group_message_events
            WHERE chat_id=? AND event_at>=? AND user_id<>'' GROUP BY user_id
            ORDER BY n DESC,user_id LIMIT 20""",(str(chat_id),since.isoformat())).fetchall()

def _display_members(chat_id, ids):
    if not ids: return {}
    marks=",".join("?" for _ in ids)
    with connect() as db:
        rows=db.execute(f"SELECT user_id,first_name,username,last_seen FROM mg_group_members WHERE chat_id=? AND user_id IN ({marks})",
                        [str(chat_id)]+[str(x) for x in ids]).fetchall()
    return {str(r["user_id"]):r for r in rows}

def handle_advanced_group_message(bot, message):
    chat=message.get("chat") or {}
    sender=message.get("from") or message.get("from_user") or {}
    if chat.get("type") not in GROUP_TYPES or chat.get("id") is None:
        return False
    chat_id, uid=chat["id"],sender.get("id")
    raw=str(message.get("text") or "").strip()
    norm=_norm(raw)
    if not norm: return False

    # Member-facing appeal flow: reply to a warning message or use the latest warning.
    if norm.startswith("اعتراض به اخطار"):
        _ensure()
        reason=raw[len("اعتراض به اخطار"):].strip()
        if len(reason)<5:
            _send(bot,chat_id,"برای ثبت اعتراض، دلیل را کامل‌تر بنویس: اعتراض به اخطار توضیحات")
            return True
        with connect() as db:
            warning=db.execute("SELECT id FROM mg_group_warnings WHERE chat_id=? AND user_id=? AND active=1 ORDER BY id DESC LIMIT 1",
                               (str(chat_id),str(uid))).fetchone()
            db.execute("INSERT INTO mg_group_appeals(chat_id,warning_id,user_id,body,created_at) VALUES(?,?,?,?,?)",
                       (str(chat_id),int(warning["id"]) if warning else None,str(uid),reason[:1000],datetime.now(timezone.utc).isoformat()))
            appeal_id=db.execute("SELECT last_insert_rowid()").fetchone()[0]
        _send(bot,chat_id,f"📨 اعتراض شما با شماره <b>#{appeal_id}</b> ثبت شد و در صف بررسی مدیران قرار گرفت.")
        return True

    admin_commands=("چالش هفتگی","آمار مدیریتی گروه","گزارش مدیران","اعضای غیرفعال","پرونده عضو","اخطار عضو","ثبت اخطار","فهرست اعتراض‌ها","بررسی اعتراض","تنظیم امنیت")
    if not any(norm==x or norm.startswith(x+" ") for x in admin_commands):
        return False
    _ensure()
    if not _admin(bot,chat_id,uid):
        _send(bot,chat_id,"⛔ این فرمان فقط برای مدیر تأییدشده همین گروه فعال است.")
        return True

    now=datetime.now(timezone.utc)
    if norm=="چالش هفتگی":
        settings=get_group_settings(chat_id)
        if settings.get("weekly_challenge_enabled", True) is False:
            _send(bot,chat_id,"⏸️ چالش هفتگی توسط مدیران این گروه غیرفعال شده است.")
            return True
        since=now-timedelta(days=7)
        rows=_period_counts(chat_id,since)
        members=_display_members(chat_id,[r["user_id"] for r in rows[:10]])
        with connect() as db:
            total=db.execute("SELECT COUNT(*) AS n FROM mg_group_message_events WHERE chat_id=? AND event_at>=?",
                              (str(chat_id),since.isoformat())).fetchone()["n"]
        lines=["🏁 <b>چالش هفتگی فعالیت گروه</b>","━━━━━━━━━━━━━━━━━━",
               "هدف پیشنهادی: ۳۰ پیام معتبر طی ۷ روز؛ امتیازها نمایشی و غیرپولی‌اند.",
               f"مجموع پیام‌های ثبت‌شده: <b>{total}</b>",""]
        for i,r in enumerate(rows[:10],1):
            m=members.get(str(r["user_id"]))
            name=(m["first_name"] or m["username"] or "عضو") if m else "عضو"
            lines.append(f"{i}. {html.escape(str(name)[:28])} — {int(r['n'])} پیام")
        if not rows: lines.append("هنوز فعالیتی در بازه هفتگی ثبت نشده است.")
        _send(bot,chat_id,"\n".join(lines)); return True

    if norm=="آمار مدیریتی گروه":
        with connect() as db:
            totals=db.execute("SELECT COUNT(*) AS n,COUNT(DISTINCT user_id) AS u FROM mg_group_message_events WHERE chat_id=? AND event_at>=?",
                              (str(chat_id),(now-timedelta(days=7)).isoformat())).fetchone()
            members=db.execute("SELECT COUNT(*) AS n FROM mg_group_members WHERE chat_id=?",(str(chat_id),)).fetchone()
            warnings=db.execute("SELECT COUNT(*) AS n FROM mg_group_warnings WHERE chat_id=? AND active=1",(str(chat_id),)).fetchone()
            appeals=db.execute("SELECT COUNT(*) AS n FROM mg_group_appeals WHERE chat_id=? AND status='open'",(str(chat_id),)).fetchone()
        _send(bot,chat_id,"📊 <b>داشبورد مدیریتی گروه</b>\n━━━━━━━━━━━━━━━━━━\n"
             f"👥 اعضای ثبت‌شده: <b>{members['n']}</b>\n💬 پیام‌های ۷ روز: <b>{totals['n']}</b>\n"
             f"🟢 اعضای فعال ۷ روز: <b>{totals['u']}</b>\n⚠️ اخطارهای فعال: <b>{warnings['n']}</b>\n"
             f"📨 اعتراض‌های باز: <b>{appeals['n']}</b>\n"
             "نمودار متنی فعالیت بر پایه داده‌های واقعی ثبت‌شده است؛ اعضای تازه‌وارد ممکن است هنوز در آمار کامل نباشند.")
        return True

    if norm=="گزارش مدیران":
        with connect() as db:
            rows=db.execute("""SELECT actor_id,action,COUNT(*) AS n FROM audit_logs
                WHERE created_at>=? AND detail LIKE ?
                GROUP BY actor_id,action ORDER BY n DESC LIMIT 15""",
                ((now-timedelta(days=7)).isoformat(),f"%chat_id={chat_id};%")).fetchall()
        lines=["🧾 <b>گزارش رویدادهای مدیریتی (۷ روز اخیر)</b>"]
        lines += [f"• مدیر {html.escape(str(r['actor_id']))} — {html.escape(str(r['action']))}: {r['n']}" for r in rows]
        if not rows: lines.append("رویداد مدیریتی ثبت‌شده‌ای برای این گروه پیدا نشد.")
        _send(bot,chat_id,"\n".join(lines)); return True

    if norm=="اعضای غیرفعال":
        cutoff=(now-timedelta(days=7)).isoformat()
        with connect() as db:
            rows=db.execute("SELECT user_id,first_name,username,last_seen FROM mg_group_members WHERE chat_id=? AND last_seen<? ORDER BY last_seen LIMIT 30",
                            (str(chat_id),cutoff)).fetchall()
        lines=["🌙 <b>اعضای بدون فعالیت ثبت‌شده در ۷ روز اخیر</b>"]
        lines += [f"• {html.escape(str(r['first_name'] or r['username'] or 'عضو'))} — شناسه <code>{html.escape(str(r['user_id']))}</code>" for r in rows]
        if not rows: lines.append("عضو غیرفعال ثبت‌شده‌ای وجود ندارد.")
        lines.append("\nاین فهرست فقط بر اساس پیام‌های مشاهده‌شده توسط ربات است و وضعیت واقعی حضور را قطعی نمی‌کند.")
        _send(bot,chat_id,"\n".join(lines)); return True

    if norm.startswith("پرونده عضو"):
        target=(message.get("reply_to_message") or {}).get("from") or {}
        if not target.get("id"):
            _send(bot,chat_id,"برای مشاهده پرونده، به پیام عضو پاسخ بده و بنویس: پرونده عضو")
            return True
        _send(bot,chat_id,_member_case(chat_id,target)); return True

    if norm.startswith("اخطار عضو") or norm.startswith("ثبت اخطار"):
        target=(message.get("reply_to_message") or {}).get("from") or {}
        reason=re.sub(r"^(اخطار عضو|ثبت اخطار)","",raw,flags=re.I).strip()
        if not target.get("id") or target.get("is_bot") or len(reason)<3:
            _send(bot,chat_id,"به پیام عضو پاسخ بده و دلیل را بنویس: اخطار عضو دلیل")
            return True
        with connect() as db:
            cur=db.execute("INSERT INTO mg_group_warnings(chat_id,user_id,actor_id,reason,created_at) VALUES(?,?,?,?,?)",
                (str(chat_id),str(target["id"]),str(uid),reason[:500],now.isoformat()))
            wid=cur.lastrowid
        _send(bot,chat_id,f"⚠️ اخطار شماره <b>#{wid}</b> برای عضو ثبت شد. دلیل: {html.escape(reason[:300])}")
        return True

    if norm=="فهرست اعتراض‌ها":
        with connect() as db:
            rows=db.execute("SELECT id,user_id,body,created_at FROM mg_group_appeals WHERE chat_id=? AND status='open' ORDER BY id LIMIT 20",
                            (str(chat_id),)).fetchall()
        lines=["📨 <b>صف اعتراض‌های باز</b>"]
        lines += [f"#{r['id']} | عضو <code>{html.escape(str(r['user_id']))}</code>\n{html.escape(str(r['body'])[:300])}" for r in rows]
        if not rows: lines.append("اعتراض بازی وجود ندارد.")
        _send(bot,chat_id,"\n\n".join(lines)); return True

    if norm.startswith("بررسی اعتراض"):
        m=re.fullmatch(r"بررسی اعتراض\s+(\d+)\s+(تأیید|تایید|رد)",norm)
        if not m:
            _send(bot,chat_id,"فرمت: بررسی اعتراض ۱۲ تأیید یا بررسی اعتراض ۱۲ رد")
            return True
        aid=int(m.group(1)); status="approved" if m.group(2) in ("تأیید","تایید") else "rejected"
        with connect() as db:
            appeal=db.execute("SELECT warning_id FROM mg_group_appeals WHERE id=? AND chat_id=? AND status='open'",
                              (aid,str(chat_id))).fetchone()
            cur=db.execute("UPDATE mg_group_appeals SET status=?,reviewed_by=? WHERE id=? AND chat_id=? AND status='open'",
                           (status,str(uid),aid,str(chat_id)))
            if cur.rowcount and status=="approved" and appeal and appeal["warning_id"]:
                db.execute("UPDATE mg_group_warnings SET active=0 WHERE id=? AND chat_id=?",
                           (int(appeal["warning_id"]),str(chat_id)))
        _send(bot,chat_id,"✅ اعتراض تأیید شد و اخطار مرتبط غیرفعال شد." if cur.rowcount and status=="approved" else
              ("✅ نتیجه اعتراض ثبت شد." if cur.rowcount else "اعتراض باز با این شماره پیدا نشد."))
        return True

    if norm.startswith("تنظیم امنیت"):
        parts=norm.split()
        if len(parts)!=3 or parts[1] not in ("خوشامد","چالش") or parts[2] not in ("روشن","خاموش"):
            _send(bot,chat_id,"فرمت: تنظیم امنیت خوشامد روشن/خاموش یا تنظیم امنیت چالش روشن/خاموش")
            return True
        settings=get_group_settings(chat_id)
        key={"خوشامد":"welcome_enabled","چالش":"weekly_challenge_enabled"}[parts[1]]
        old_value=bool(settings.get(key, True))
        new_value=(parts[2]=="روشن")
        settings[key]=new_value
        set_group_settings(chat_id,settings)
        if old_value != new_value:
            log_action(uid,"group_setting_changed",
                       f"chat_id={chat_id}; key={key}; old={int(old_value)}; new={int(new_value)}")
        _send(bot,chat_id,"✅ تنظیم گروه ذخیره شد.")
        return True
    return False

def _member_case(chat_id,target):
    uid=str(target["id"])
    with connect() as db:
        member=db.execute("SELECT first_name,username,message_count,last_seen FROM mg_group_members WHERE chat_id=? AND user_id=?",
                          (str(chat_id),uid)).fetchone()
        warnings=db.execute("SELECT id,reason,created_at,active FROM mg_group_warnings WHERE chat_id=? AND user_id=? ORDER BY id DESC LIMIT 10",
                            (str(chat_id),uid)).fetchall()
        appeals=db.execute("SELECT id,body,status,created_at FROM mg_group_appeals WHERE chat_id=? AND user_id=? ORDER BY id DESC LIMIT 5",
                           (str(chat_id),uid)).fetchall()
    name=html.escape(str((member["first_name"] or member["username"]) if member else target.get("first_name") or "عضو"))
    lines=[f"📁 <b>پرونده عضو: {name}</b>",f"شناسه: <code>{html.escape(uid)}</code>"]
    if member: lines += [f"پیام‌های معتبر ثبت‌شده: {member['message_count']}",f"آخرین فعالیت: {html.escape(str(member['last_seen'] or 'نامشخص'))}"]
    lines.append("\n<b>اخطارها</b>")
    lines += [f"#{w['id']} | {'فعال' if w['active'] else 'بسته'} | {html.escape(w['reason'])}" for w in warnings] or ["بدون اخطار ثبت‌شده"]
    lines.append("\n<b>اعتراض‌ها</b>")
    lines += [f"#{a['id']} | {html.escape(a['status'])} | {html.escape(a['body'][:160])}" for a in appeals] or ["بدون اعتراض ثبت‌شده"]
    return "\n".join(lines)
