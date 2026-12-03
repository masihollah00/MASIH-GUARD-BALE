"""Group welcome/leave, pin, stats and permission-checked tag panel."""
import html
import logging
import time
from datetime import datetime, timezone, timedelta
import jdatetime
from config import TIMEZONE
from database import connect, get_group_settings, set_group_settings
from moderation_service import is_group_admin

GROUP_TYPES = ("group", "supergroup")


def _ensure():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS mg_group_members(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL, first_name TEXT NOT NULL DEFAULT '',
            username TEXT NOT NULL DEFAULT '', joined_at TEXT, last_seen TEXT NOT NULL,
            message_count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(chat_id,user_id))""")


def _welcome_identity(member):
    username = str(member.get("username") or member.get("user_name") or "").strip().lstrip("@")
    if username:
        return "@" + username
    return str(member.get("first_name") or "دوست تازه‌وارد")


def _welcome_caption(member, settings, now=None):
    now = (now or datetime.now(TIMEZONE)).astimezone(TIMEZONE)
    jalali = jdatetime.date.fromgregorian(date=now.date())
    weekdays = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")
    months = ("فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
              "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند")
    identity = html.escape(_welcome_identity(member))
    first_name = html.escape(str(member.get("first_name") or "دوست تازه‌وارد"))
    values = {
        "{name}": first_name,
        "{username}": identity,
        "{time}": now.strftime("%H:%M:%S"),
        "{date}": f"{jalali.year:04d}/{jalali.month:02d}/{jalali.day:02d}",
        "{weekday}": weekdays[now.weekday()],
        "{month}": months[jalali.month - 1],
    }
    template = str(settings.get("welcome_text_template") or "").strip()
    if template:
        rendered = template[:900]
        for key, value in values.items():
            rendered = rendered.replace(key, value)
        return "✨ <b>خوش آمدی!</b>\n━━━━━━━━━━━━━━━━━━━━\n" + html.escape(rendered).replace("&lt;b&gt;", "&lt;b&gt;") + "\n\n『 Masih Hackring 』"
    return (
        "╭━━━━━━━━━━━━━━━━━━╮\n"
        "       ✨ <b>عضو جدید وارد شد</b> ✨\n"
        "╰━━━━━━━━━━━━━━━━━━╯\n\n"
        f"👤 <b>نام کاربری:</b> {identity}\n"
        f"🕒 <b>زمان ورود:</b> {now:%H:%M:%S}\n"
        f"📅 <b>تاریخ خورشیدی:</b> {months[jalali.month - 1]}، {weekdays[now.weekday()]}، {jalali:%Y/%m/%d}\n\n"
        f"🌟 {first_name} عزیز، به جمع ما خوش آمدی!\n"
        "امیدواریم لحظه‌های خوبی کنار هم بسازیم.\n\n"
        "『 Masih Hackring 』"
    )


def _send_welcome(bot, chat_id, member, settings):
    caption = _welcome_caption(member, settings)
    animation = str(settings.get("welcome_gif") or "").strip()
    if animation:
        try:
            sender = getattr(bot, "call", None)
            if sender is None:
                raise RuntimeError("Bale client does not expose generic API calls")
            return sender("sendAnimation", chat_id=chat_id, animation=animation,
                          caption=caption, parse_mode="HTML")
        except Exception:
            logging.getLogger("masih-guard-bale").exception(
                "Welcome GIF could not be sent; falling back to formatted text"
            )
    return bot.send_message(chat_id, caption, parse_mode="HTML")


def record_group_activity(bot, message):
    chat = message.get("chat") or {}
    if chat.get("type") not in GROUP_TYPES:
        return
    chat_id = chat.get("id")
    _ensure()
    now = datetime.now(timezone.utc).isoformat()
    sender = message.get("from") or message.get("from_user") or {}
    if sender.get("id") is not None and not sender.get("is_bot"):
        with connect() as db:
            db.execute("""INSERT INTO mg_group_members
                (chat_id,user_id,first_name,username,last_seen,message_count)
                VALUES(?,?,?,?,?,1)
                ON CONFLICT(chat_id,user_id) DO UPDATE SET
                first_name=excluded.first_name,username=excluded.username,
                last_seen=excluded.last_seen,message_count=mg_group_members.message_count+1""",
                (str(chat_id),str(sender["id"]),str(sender.get("first_name") or "عضو"),
                 str(sender.get("username") or ""),now))
    settings = get_group_settings(chat_id)
    for member in message.get("new_chat_members") or []:
        if member.get("is_bot"):
            continue
        with connect() as db:
            db.execute("""INSERT INTO mg_group_members
                (chat_id,user_id,first_name,username,joined_at,last_seen,message_count)
                VALUES(?,?,?,?,?,?,0) ON CONFLICT(chat_id,user_id) DO UPDATE SET
                joined_at=COALESCE(mg_group_members.joined_at,excluded.joined_at),
                first_name=excluded.first_name,username=excluded.username""",
                (str(chat_id),str(member.get("id")),str(member.get("first_name") or "عضو"),
                 str(member.get("username") or ""),now,now))
        if settings.get("welcome_enabled", True):
            try:
                _send_welcome(bot, chat_id, member, settings)
            except Exception:
                logging.getLogger("masih-guard-bale").exception("Formatted welcome message failed")
        rules_text = str(settings.get("group_rules_text") or "").strip()
        if rules_text and settings.get("rules_on_join", True):
            try:
                bot.send_message(chat_id, "📜 <b>قوانین گروه</b>\\n━━━━━━━━━━━━━━━━━━━━\\n" + html.escape(rules_text[:3500]), parse_mode="HTML")
            except Exception:
                logging.getLogger("masih-guard-bale").exception("Group rules message failed")
    left=message.get("left_chat_member") or message.get("left_member")
    if left and not left.get("is_bot") and settings.get("goodbye_enabled", True):
        name=html.escape(str(left.get("first_name") or "یکی از اعضا"))
        try:
            goodbye_template = str(settings.get("goodbye_text_template") or "").strip()
            if goodbye_template:
                rendered = goodbye_template.replace("{name}", name).replace(
                    "{username}", html.escape(_welcome_identity(left))
                )
                bot.send_message(chat_id, rendered[:3500], parse_mode="HTML")
            else:
                bot.send_message(chat_id, f"🚪 <b>{name}</b> از گروه خارج شد.\n『 Masih Hackring 』", parse_mode="HTML")
        except Exception:
            logging.getLogger("masih-guard-bale").exception("Custom goodbye message failed")


def _admin(bot, chat_id, uid):
    return is_group_admin(bot,chat_id,uid) is True


def _send(bot, chat_id, text, keyboard=None):
    kwargs={"parse_mode":"HTML"}
    if keyboard: kwargs["reply_markup"]={"inline_keyboard":keyboard}
    return bot.send_message(chat_id,text,**kwargs)


def _keyboard():
    return [
        [{"text":"👋 خوشامدگویی روشن/خاموش","callback_data":"gt:welcome"},{"text":"🚪 خداحافظی روشن/خاموش","callback_data":"gt:goodbye"}],
        [{"text":"🎞️ تنظیم گیف و متن ورود","callback_data":"gt:welcomehelp"}],
        [{"text":"📜 تنظیم قوانین گروه","callback_data":"gt:ruleshelp"},{"text":"👁️ پیش‌نمایش خوشامد","callback_data":"gt:preview"}],
        [{"text":"🚪 تنظیم متن خداحافظی","callback_data":"gt:goodbyehelp"},{"text":"📋 نمایش قوانین","callback_data":"gt:rules"}],
        [{"text":"📜 نمایش قوانین هنگام ورود روشن/خاموش","callback_data":"gt:rules_toggle"}],
        [{"text":"📊 آمار گروه","callback_data":"gt:stats"},{"text":"📌 راهنمای پین","callback_data":"gt:pinhelp"}],
        [{"text":"🏷️ تگ اعضای فعال","callback_data":"gt:tag:active"}],
        [{"text":"🏷️ تگ همه اعضای ثبت‌شده","callback_data":"gt:tag:all"}],
        [{"text":"🛡️ تگ مدیران","callback_data":"gt:tag:admins"},{"text":"👑 تگ مالک","callback_data":"gt:tag:owner"}],
        [{"text":"👤 تگ اعضای عادی","callback_data":"gt:tag:regular"},{"text":"🆕 تگ تازه‌واردها","callback_data":"gt:tag:new"}]
    ]


def _stats(chat_id):
    _ensure()
    cutoff=(datetime.now(timezone.utc)-timedelta(days=7)).isoformat()
    with connect() as db:
        row=db.execute("""SELECT COUNT(*) AS members,
            SUM(CASE WHEN last_seen>=? THEN 1 ELSE 0 END) AS active,
            COALESCE(SUM(message_count),0) AS messages
            FROM mg_group_members WHERE chat_id=?""",(cutoff,str(chat_id))).fetchone()
    return (f"📊 <b>آمار ثبت‌شده گروه</b>\n👥 اعضای مشاهده‌شده: <b>{row['members'] or 0}</b>\n"
            f"🟢 فعال در ۷ روز اخیر: <b>{row['active'] or 0}</b>\n"
            f"💬 پیام‌های ثبت‌شده: <b>{row['messages'] or 0}</b>\n"
            "ℹ️ آمار از زمان فعال‌شدن ثبت فعالیت محاسبه می‌شود؛ API بله فهرست کامل اعضای قدیمی را ارائه نمی‌کند.")


def _targets(bot, chat_id, mode):
    _ensure()
    now=datetime.now(timezone.utc)
    with connect() as db:
        rows=db.execute("SELECT user_id,first_name,joined_at,last_seen FROM mg_group_members WHERE chat_id=? ORDER BY last_seen DESC LIMIT 100",(str(chat_id),)).fetchall()
    result=[]
    for row in rows:
        try: seen=datetime.fromisoformat(row["last_seen"])
        except Exception: seen=datetime.min.replace(tzinfo=timezone.utc)
        try: joined=datetime.fromisoformat(row["joined_at"]) if row["joined_at"] else None
        except Exception: joined=None
        if mode=="active" and seen < now-timedelta(days=7): continue
        if mode=="new" and (joined is None or joined < now-timedelta(days=1)): continue
        try:
            member=bot.get_chat_member(chat_id,row["user_id"]) or {}
            status=member.get("status") or member.get("role") or ""
            if isinstance(status,dict): status=status.get("status") or status.get("name") or ""
            status=str(status).casefold().split(".")[-1]
        except Exception: status=""
        admin=status in ("administrator","admin","creator","owner")
        owner=status in ("creator","owner")
        if mode=="admins" and not admin: continue
        if mode=="owner" and not owner: continue
        if mode=="regular" and admin: continue
        if status in ("left","kicked","banned"): continue
        result.append((str(row["user_id"]),str(row["first_name"] or "عضو")))
    return result


def _tag(bot, chat_id, mode):
    settings=get_group_settings(chat_id)
    now=time.time()
    if now-float(settings.get("last_group_tag_at",0) or 0)<60:
        return "⏳ برای جلوگیری از مزاحمت، بین نوبت‌های تگ گروهی باید ۶۰ ثانیه فاصله باشد."
    people=_targets(bot,chat_id,mode)
    if not people: return "ℹ️ عضوی برای این دسته در فهرست مشاهده‌شده ربات پیدا نشد."
    offset=int(settings.get("tag_offset_"+mode,0) or 0)
    if offset>=len(people): offset=0
    batch=people[offset:offset+30]
    next_offset=offset+len(batch)
    settings["tag_offset_"+mode]=0 if next_offset>=len(people) else next_offset
    settings["last_group_tag_at"]=now
    set_group_settings(chat_id,settings)
    for start in range(0,len(batch),10):
        tags=[f'<a href="tg://user?id={html.escape(uid,quote=True)}">{html.escape(name[:48])}</a>' for uid,name in batch[start:start+10]]
        _send(bot,chat_id,"🏷️ <b>اشاره به اعضا</b>\n"+ "، ".join(tags))
    remaining=max(0,len(people)-next_offset)
    return f"✅ به {len(batch)} نفر از {len(people)} عضو ثبت‌شده اشاره شد." + (f"\n➡️ برای ادامه تگ {remaining} عضو بعدی، همین گزینه را پس از ۶۰ ثانیه دوباره بزن." if remaining else "")

def handle_group_tools_message(bot, message):
    chat=message.get("chat") or {}
    if chat.get("type") not in GROUP_TYPES: return False
    text=str(message.get("text") or "").strip().casefold().replace("ي","ی").replace("ك","ک")
    # Bare «پنل» belongs to the main bot panel; group tools open only via explicit group-panel commands.
    actions={"پنل","پنل گروه","پنل مدیریت گروه","/gpanel","آمار گروه","آمار گپ","/gstats","پین","سنجاق","/pin","برداشتن پین","حذف پین","/unpin",
             "/setwelcomegif","/unsetwelcomegif","/setwelcometext","/resetwelcometext"}
    prefixes = ("/setwelcomegif", "/unsetwelcomegif", "/setwelcometext", "/resetwelcometext", "/setrules", "/clearrules", "/setgoodbyetext", "/resetgoodbyetext")
    if text == "پنل": return False
    if text not in actions and not any(text == p or text.startswith(p + " ") for p in prefixes): return False
    sender=message.get("from") or message.get("from_user") or {}
    uid=sender.get("id"); chat_id=chat.get("id")
    if uid is None or not _admin(bot,chat_id,uid):
        _send(bot,chat_id,"⛔ فقط مدیران و مالک همین گروه اجازه استفاده از این فرمان را دارند.")
        return True
    if any(text == p or text.startswith(p + " ") for p in prefixes):
        settings=get_group_settings(chat_id)
    else:
        settings={}
    if text.startswith("/setrules"):
        value = text[len("/setrules"):].strip()
        if not value or len(value) > 3500:
            _send(bot, chat_id, "فرمت: <code>/setrules متن قوانین</code> (حداکثر ۳۵۰۰ نویسه)")
        else:
            settings["group_rules_text"] = value
            settings.setdefault("rules_on_join", True)
            set_group_settings(chat_id, settings)
            _send(bot, chat_id, "✅ قوانین اختصاصی همین گروه ذخیره شد.")
        return True
    if text == "/clearrules":
        settings.pop("group_rules_text", None)
        set_group_settings(chat_id, settings)
        _send(bot, chat_id, "✅ قوانین اختصاصی گروه حذف شد.")
        return True
    if text.startswith("/setgoodbyetext"):
        value = text[len("/setgoodbyetext"):].strip()
        if not value or len(value) > 3000:
            _send(bot, chat_id, "فرمت: <code>/setgoodbyetext متن خداحافظی</code>")
        else:
            settings["goodbye_text_template"] = value
            set_group_settings(chat_id, settings)
            _send(bot, chat_id, "✅ متن خداحافظی اختصاصی ذخیره شد. متغیرها: {name} و {username}")
        return True
    if text == "/resetgoodbyetext":
        settings.pop("goodbye_text_template", None)
        set_group_settings(chat_id, settings)
        _send(bot, chat_id, "✅ متن خداحافظی به پیش‌فرض برگشت.")
        return True
    if text.startswith("/setwelcomegif") or text.startswith("/unsetwelcomegif") or text.startswith("/setwelcometext") or text.startswith("/resetwelcometext"):
        reply = message.get("reply_to_message") or message.get("reply_to") or {}
        if text.startswith("/unsetwelcomegif"):
            settings.pop("welcome_gif", None)
            set_group_settings(chat_id, settings)
            _send(bot, chat_id, "✅ گیف خوشامدگویی حذف شد؛ از این پس فقط متن شیک ورود ارسال می‌شود.")
        elif text.startswith("/resetwelcometext"):
            settings.pop("welcome_text_template", None)
            set_group_settings(chat_id, settings)
            _send(bot, chat_id, "✅ متن خوشامدگویی به قالب حرفه‌ای پیش‌فرض برگشت.")
        elif text.startswith("/setwelcometext"):
            template = text[len("/setwelcometext"):].strip()
            if not template or len(template) > 900:
                _send(bot, chat_id, "فرمت: <code>/setwelcometext متن خوشامدگویی</code> (حداکثر ۹۰۰ نویسه)")
            else:
                settings["welcome_text_template"] = template
                set_group_settings(chat_id, settings)
                _send(bot, chat_id, "✅ متن سفارشی خوشامدگویی ذخیره شد. متغیرها: <code>{name}</code>، <code>{username}</code>، <code>{time}</code>، <code>{date}</code>، <code>{weekday}</code>، <code>{month}</code>")
        else:
            parts = text.split(maxsplit=1)
            gif = parts[1].strip() if len(parts) == 2 else ""
            media = reply.get("animation") or reply.get("document") or {}
            if not gif and isinstance(media, dict):
                mime = str(media.get("mime_type") or "").lower()
                filename = str(media.get("file_name") or "").lower()
                if "gif" in mime or filename.endswith(".gif") or reply.get("animation"):
                    gif = str(media.get("file_id") or "")
            if not gif:
                _send(bot, chat_id, "برای تنظیم گیف، روی پیام GIF ریپلای کن و <code>/setwelcomegif</code> بفرست؛ یا لینک HTTPS گیف را بعد از فرمان قرار بده.")
            elif len(gif) > 1000 or ("://" in gif and not gif.startswith("https://")):
                _send(bot, chat_id, "⚠️ فقط شناسه فایل GIF یا لینک HTTPS معتبر پذیرفته می‌شود.")
            else:
                settings["welcome_gif"] = gif
                set_group_settings(chat_id, settings)
                _send(bot, chat_id, "✅ گیف ورود ذخیره شد. هنگام ورود عضو جدید، گیف بالای متن خوشامدگویی نمایش داده می‌شود.")
        return True
    if text in ("پنل","پنل گروه","پنل مدیریت گروه","/gpanel"):
        _send(bot,chat_id,"🛡️ <b>پنل مدیریت گروه | MASIH GUARD</b>\nدسترسی فقط برای مدیران و مالک همین گروه.",_keyboard())
    elif text in ("آمار گروه","آمار گپ","/gstats"):
        _send(bot,chat_id,_stats(chat_id))
    elif text in ("پین","سنجاق","/pin"):
        reply=message.get("reply_to_message") or message.get("reply_to") or {}
        mid=reply.get("message_id") or reply.get("id")
        if mid is None: _send(bot,chat_id,"برای پین‌کردن، روی پیام موردنظر ریپلای کن و «پین» بفرست.")
        else:
            try: bot.pin_chat_message(chat_id,mid,disable_notification=True); _send(bot,chat_id,"📌 پیام سنجاق شد.")
            except Exception: _send(bot,chat_id,"⚠️ پین انجام نشد؛ مجوز سنجاق پیام ربات را بررسی کن.")
    else:
        reply=message.get("reply_to_message") or message.get("reply_to") or {}
        mid=reply.get("message_id") or reply.get("id")
        try: bot.unpin_chat_message(chat_id,mid); _send(bot,chat_id,"📌 سنجاق پیام برداشته شد.")
        except Exception: _send(bot,chat_id,"⚠️ برداشتن سنجاق انجام نشد؛ مجوز ربات یا وجود پیام سنجاق‌شده را بررسی کن.")
    return True


def handle_group_tools_callback(bot, callback):
    data=str(callback.get("data") or "")
    if not data.startswith("gt:"): return False
    message=callback.get("message") or {}; chat=message.get("chat") or {}
    actor=callback.get("from") or callback.get("from_user") or {}
    chat_id=chat.get("id"); uid=actor.get("id")
    callback_id=callback.get("id") or callback.get("callback_query_id")
    if chat.get("type") not in GROUP_TYPES or uid is None or not _admin(bot,chat_id,uid):
        if callback_id:
            try: bot.answer_callback(callback_id,"⛔ فقط مدیران و مالک همین گروه مجازند.",show_alert=True)
            except Exception: pass
        return True
    if callback_id:
        try: bot.answer_callback(callback_id)
        except Exception: pass
    action=data[3:]; settings=get_group_settings(chat_id)
    if action in ("welcome","goodbye"):
        key="welcome_enabled" if action=="welcome" else "goodbye_enabled"
        settings[key]=not settings.get(key,True); set_group_settings(chat_id,settings)
        label="خوشامدگویی" if action=="welcome" else "خداحافظی"
        _send(bot,chat_id,f"✅ {label} اکنون <b>{'روشن' if settings[key] else 'خاموش'}</b> است.")
    elif action=="welcomehelp":
        _send(bot, chat_id,
              "🎞️ <b>تنظیم خوشامدگویی حرفه‌ای</b>\n━━━━━━━━━━━━━━━━━━━━\n"
              "برای ثبت GIF: روی پیام GIF ریپلای کن و <code>/setwelcomegif</code> بفرست.\n"
              "یا لینک HTTPS را وارد کن: <code>/setwelcomegif https://example.com/welcome.gif</code>\n"
              "حذف GIF: <code>/unsetwelcomegif</code>\n"
              "تغییر متن: <code>/setwelcometext متن</code>\n"
              "بازگشت به متن پیش‌فرض: <code>/resetwelcometext</code>\n\n"
              "متغیرها: <code>{name}</code> نام نمایشی، <code>{username}</code> نام کاربری، "
              "<code>{time}</code> ساعت، <code>{date}</code> تاریخ شمسی، "
              "<code>{weekday}</code> روز هفته، <code>{month}</code> ماه")
    elif action=="ruleshelp":
        _send(bot, chat_id, "📜 <b>مدیریت قوانین اختصاصی</b>\\n<code>/setrules متن قوانین</code> برای ثبت\\n<code>/clearrules</code> برای حذف. قوانین فقط برای همین گروه ذخیره می‌شوند.")
    elif action=="rules_toggle":
        settings["rules_on_join"] = not settings.get("rules_on_join", True)
        set_group_settings(chat_id, settings)
        _send(bot, chat_id, "📜 نمایش قوانین هنگام ورود اکنون <b>" + ("روشن" if settings["rules_on_join"] else "خاموش") + "</b> است.")
    elif action=="rules":
        rules_text = str(settings.get("group_rules_text") or "").strip()
        _send(bot, chat_id, "📜 <b>قوانین این گروه</b>\\n" + html.escape(rules_text[:3500]) if rules_text else "ℹ️ هنوز قانونی ثبت نشده است.")
    elif action=="preview":
        _send_welcome(bot, chat_id, {"first_name":"عضو آزمایشی","username":"sample_member"}, settings)
        rules_text = str(settings.get("group_rules_text") or "").strip()
        if rules_text and settings.get("rules_on_join", True):
            _send(bot, chat_id, "📜 <b>قوانین گروه</b>\\n" + html.escape(rules_text[:3500]))
    elif action=="goodbyehelp":
        _send(bot, chat_id, "🚪 <b>تنظیم خداحافظی</b>\\n<code>/setgoodbyetext متن</code>\\n<code>/resetgoodbyetext</code>\\nمتغیرها: <code>{name}</code> و <code>{username}</code>")
    elif action=="stats": _send(bot,chat_id,_stats(chat_id))
    elif action=="pinhelp": _send(bot,chat_id,"📌 برای پین: روی پیام ریپلای کن و «پین» بفرست.\nبرای برداشتن سنجاق: «برداشتن پین»")
    elif action.startswith("tag:"):
        mode=action.split(":",1)[1]
        if mode not in ("active","all","admins","owner","regular","new"): _send(bot,chat_id,"درخواست نامعتبر است.")
        else: _send(bot,chat_id,_tag(bot,chat_id,mode))
    return True
