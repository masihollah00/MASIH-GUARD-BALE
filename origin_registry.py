"""Group-scoped registry for member-provided 'asl' (original) messages."""
from database import connect


def init_origin_registry():
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS group_origins (
                chat_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                display_name TEXT NOT NULL DEFAULT '',
                origin_text TEXT NOT NULL,
                source_message_id TEXT NOT NULL DEFAULT '',
                registered_by TEXT NOT NULL,
                registered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                active INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (chat_id, user_id)
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_group_origins_active ON group_origins(chat_id, active)")


def _reply(message):
    return message.get("reply_to_message") or message.get("reply_to") or {}


def _sender(message):
    return message.get("from") or message.get("from_user") or message.get("sender") or {}


def _display_name(user):
    name = " ".join(str(user.get(k) or "").strip() for k in ("first_name", "last_name")).strip()
    username = str(user.get("username") or user.get("user_name") or "").strip().lstrip("@")
    if name and username:
        return f"{name} (@{username})"
    return name or (f"@{username}" if username else str(user.get("id") or "کاربر"))


def _get_origin(chat_id, user_id):
    with connect() as db:
        return db.execute(
            "SELECT display_name, origin_text, registered_by, registered_at "
            "FROM group_origins WHERE chat_id=? AND user_id=? AND active=1",
            (str(chat_id), str(user_id)),
        ).fetchone()


def handle_origin_message(bot, message, admin_check):
    """Handle Persian register/retrieve commands. Return True when consumed."""
    chat = message.get("chat") or {}
    if chat.get("type") not in ("group", "supergroup"):
        return False
    chat_id = chat.get("id")
    actor = _sender(message)
    actor_id = actor.get("id")
    if chat_id is None or actor_id is None:
        return False
    command = " ".join(str(message.get("text") or "").strip().split())
    if command not in {"ثبت اصل", "اصل", "اصل بده", "اصلشو بده", "اصل من", "اصل منو بده", "حذف اصل"}:
        return False

    reply = _reply(message)
    target = _sender(reply)
    target_id = target.get("id")

    if command in {"ثبت اصل", "حذف اصل"}:
        try:
            permitted = admin_check(bot, chat_id, actor_id)
        except Exception:
            permitted = None
        if permitted is not True:
            bot.send_message(chat_id, "⛔ ثبت و حذف اصل فقط برای مدیران و مالک همان گروه مجاز است.")
            return True
        if not target_id:
            bot.send_message(chat_id, "برای این کار باید روی پیام خودِ فرد ریپلای کنی.")
            return True
        if str(target_id) == str(actor_id) and command == "ثبت اصل":
            bot.send_message(chat_id, "برای ثبت اصل، روی پیام فرد موردنظر ریپلای کن؛ ثبت پیام خودت مجاز نیست.")
            return True
        if command == "حذف اصل":
            with connect() as db:
                cur = db.execute(
                    "UPDATE group_origins SET active=0 WHERE chat_id=? AND user_id=? AND active=1",
                    (str(chat_id), str(target_id)),
                )
            bot.send_message(chat_id, "✅ اصل این کاربر از دفتر گروه حذف شد." if cur.rowcount else "برای این کاربر اصل فعالی ثبت نشده است.")
            return True
        origin_text = str(reply.get("text") or reply.get("caption") or "").strip()
        if not origin_text:
            bot.send_message(chat_id, "پیام ریپلای‌شده متن یا کپشن قابل ثبت ندارد.")
            return True
        if len(origin_text) > 4000:
            bot.send_message(chat_id, "متن اصل بیش از حد طولانی است؛ لطفاً پیام کوتاه‌تری را ثبت کن.")
            return True
        import datetime
        with connect() as db:
            db.execute("""
                INSERT INTO group_origins
                    (chat_id,user_id,display_name,origin_text,source_message_id,registered_by,registered_at,active)
                VALUES(?,?,?,?,?,?,?,1)
                ON CONFLICT(chat_id,user_id) DO UPDATE SET
                    display_name=excluded.display_name,
                    origin_text=excluded.origin_text,
                    source_message_id=excluded.source_message_id,
                    registered_by=excluded.registered_by,
                    registered_at=excluded.registered_at,
                    active=1
            """, (
                str(chat_id), str(target_id), _display_name(target), origin_text,
                str(reply.get("message_id") or ""), str(actor_id),
                datetime.datetime.now(datetime.timezone.utc).isoformat(),
            ))
        bot.send_message(chat_id, f"✅ اصل {_display_name(target)} در دفتر این گروه ثبت شد.")
        return True

    if command in {"اصل من", "اصل منو بده"}:
        target_id = actor_id
        display = _display_name(actor)
    elif not target_id:
        bot.send_message(chat_id, "برای دریافت اصل، روی یکی از پیام‌های همان کاربر ریپلای کن و «اصل» بفرست؛ یا «اصل من» را ارسال کن.")
        return True
    else:
        display = _display_name(target)

    row = _get_origin(chat_id, target_id)
    if not row:
        bot.send_message(chat_id, "برای این کاربر هنوز اصلی در دفتر این گروه ثبت نشده است.")
        return True
    # Return the exact registered name/age/city text, replying to the
    # member's message when requested through a reply.
    reply_target_id = reply.get("message_id") or message.get("message_id")
    original = str(row["origin_text"] or "").strip()
    if reply_target_id:
        bot.send_message(chat_id, original, reply_to_message_id=reply_target_id)
    else:
        bot.send_message(chat_id, original)
    return True
