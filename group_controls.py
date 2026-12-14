"""Natural-language moderation controls for MASIH GUARD BALE."""
import html
import re
from database import get_group_settings, set_group_settings, log_action
from moderation_service import is_group_admin
from moderation_rules import RULES, DEFAULTS, enabled_flags, normalize

def _send(bot, chat_id, text):
    return bot.send_message(chat_id, text, parse_mode="HTML")

def _parse_title(text):
    raw = str(text or "").strip()
    patterns = (
        r"^(?:تغییر نام گروه|تغییر اسم گروه|اسم گروه(?: رو| را)? عوض کن|نام گروه(?: رو| را)? تغییر بده)(?:\s+به)?\s*(.*)$",
        r"^(?:اسم گروه رو بذار|نام گروه را بگذار|اسم گروه بشه)\s+(.+)$",
    )
    for pattern in patterns:
        match = re.match(pattern, raw, flags=re.IGNORECASE)
        if match:
            title = (match.group(1) or "").strip(" \t:：")
            return title[3:].strip() if title.startswith("به ") else title
    return None

def _parse_domain_command(text):
    value = str(text or "").strip()
    if value in ("دامنه‌های مجاز", "دامنه های مجاز", "فهرست دامنه مجاز", "لیست دامنه‌های مجاز"):
        return ("list", None)
    for prefix, action in (("مجاز کردن دامنه ", "add"), ("افزودن دامنه مجاز ", "add"),
                           ("حذف دامنه مجاز ", "remove"), ("غیرمجاز کردن دامنه ", "remove")):
        if value.startswith(prefix):
            return (action, value[len(prefix):].strip())
    return None


def _normalize_domain(value):
    candidate = str(value or "").strip().casefold()
    candidate = re.sub(r"^https?://", "", candidate)
    candidate = candidate.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    candidate = candidate.split(":", 1)[0].strip(".")
    if candidate.startswith("www."):
        candidate = candidate[4:]
    try:
        candidate = candidate.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    pattern = r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
    if not re.fullmatch(pattern, candidate):
        return None
    return candidate


def _parse_flood_command(text):
    value = normalize(text)
    if value in ("وضعیت ضدفلود", "تنظیمات ضدفلود", "وضعیت فلود"):
        return ("status", None, None)
    if value in ("بازنشانی ضدفلود", "ضدفلود پیشفرض", "ضدفلود پیش فرض"):
        return ("set", 8, 6)
    match = re.fullmatch(
        r"تنظیم ضدفلود\s+(\d+)\s+(?:(?:پیام)\s+)?(\d+)(?:\s*(?:ثانیه|ثانیه‌ای))?",
        value,
    )
    if not match:
        match = re.fullmatch(r"ضدفلود\s+(\d+)\s+پیام\s+(\d+)\s+ثانیه", value)
    if not match:
        return None
    limit, window = map(int, match.groups())
    if not 3 <= limit <= 20 or not 5 <= window <= 30:
        return ("invalid", limit, window)
    return ("set", limit, window)






def _parse_group_lock_command(text):
    value = normalize(text)
    commands = {
        "قفل گروه": ("set", True),
        "قفل گپ": ("set", True),
        "قفل چت": ("set", True),
        "بستن گروه": ("set", True),
        "بستن گپ": ("set", True),
        "باز کردن گروه": ("set", False),
        "بازکردن گروه": ("set", False),
        "باز کردن گپ": ("set", False),
        "بازکردن گپ": ("set", False),
        "باز کردن چت": ("set", False),
        "بازکردن چت": ("set", False),
        "رفع قفل گروه": ("set", False),
        "بازگشایی گروه": ("set", False),
        "آزاد کردن گروه": ("set", False),
        "وضعیت قفل گروه": ("status", None),
        "وضعیت قفل گپ": ("status", None),
        "وضعیت گروه": ("status", None),
    }
    return commands.get(value)


_GROUP_SEND_PERMISSIONS = (
    "can_send_messages", "can_send_audios", "can_send_documents",
    "can_send_photos", "can_send_videos", "can_send_video_notes",
    "can_send_voice_notes", "can_send_polls", "can_send_other_messages",
    "can_add_web_page_previews",
)


def _group_lock_status(settings):
    return bool(settings.get("group_lock_previous_permissions"))


def _parse_media_lock_command(text):
    value = normalize(text)
    if value in ("وضعیت قفل رسانه", "وضعیت قفل رسانه‌ها", "وضعیت قفل رسانه ها", "قفل‌های رسانه", "قفل های رسانه"):
        return ("status", None, None)
    kinds = (("عکس", "photo"), ("تصویر", "photo"), ("ویدیو", "video"),
             ("فیلم", "video"), ("فایل", "file"), ("استیکر", "sticker"), ("گیف", "gif"))
    for label, key in kinds:
        if value in (f"قفل {label}", f"قفل کردن {label}"):
            return ("set", key, True)
        if value in (f"باز کردن قفل {label}", f"بازکردن قفل {label}", f"رفع قفل {label}"):
            return ("set", key, False)
    return None




def _parse_spam_threshold_command(text):
    value = normalize(text)
    specs = (
        ("mention_spam", "منشن", 5, 2, 20, "تنظیم ضدمنشن", "وضعیت ضدمنشن", "بازنشانی ضدمنشن"),
        ("hashtag_spam", "هشتگ", 8, 3, 30, "تنظیم ضد هشتگ", "وضعیت ضد هشتگ", "بازنشانی ضد هشتگ"),
        ("emoji_spam", "ایموجی", 18, 4, 100, "تنظیم ضدایموجی", "وضعیت ضدایموجی", "بازنشانی ضدایموجی"),
        ("caps_spam", "حروف بزرگ", 20, 5, 80, "تنظیم ضدکپس", "وضعیت ضدکپس", "بازنشانی ضدکپس"),
        ("phone_spam", "شماره تماس", 3, 2, 10, "تنظیم ضدشماره", "وضعیت ضدشماره", "بازنشانی ضدشماره"),
        ("email_spam", "ایمیل", 2, 2, 10, "تنظیم ضدایمیل", "وضعیت ضدایمیل", "بازنشانی ضدایمیل"),
    )
    for key, label, default, minimum, maximum, set_command, status_command, reset_command in specs:
        if value == status_command:
            return ("status", key, None, default, minimum, maximum, label)
        if value in (reset_command, set_command.replace("تنظیم", "").strip() + " پیشفرض"):
            return ("set", key, default, default, minimum, maximum, label)
        match = re.fullmatch(re.escape(set_command) + r"\s+(\d+)", value)
        if match:
            count = int(match.group(1))
            if not minimum <= count <= maximum:
                return ("invalid", key, count, default, minimum, maximum, label)
            return ("set", key, count, default, minimum, maximum, label)
    return None


def _parse_content_lock_command(text):
    value = normalize(text)
    kinds = (("فوروارد", "forward"), ("پیام فورواردی", "forward"),
             ("موقعیت", "location"), ("لوکیشن", "location"),
             ("مخاطب", "contact"), ("شماره تماس", "contact"))
    for label, key in kinds:
        if value in (f"قفل {label}", f"قفل کردن {label}"):
            return ("set", key, True)
        if value in (f"باز کردن قفل {label}", f"بازکردن قفل {label}", f"رفع قفل {label}"):
            return ("set", key, False)
    if value in ("وضعیت قفل محتوا", "وضعیت قفل‌های محتوا", "وضعیت قفل های محتوا"):
        return ("status", None, None)
    return None


def _parse_trusted_user_command(text):
    value = normalize(text)
    if value in ("فهرست کاربران معتمد", "لیست کاربران معتمد", "اعضای معتمد"):
        return ("list", None)
    if value in ("اعتماد کاربر", "معتمد کردن کاربر"):
        return ("add", None)
    if value in ("لغو اعتماد کاربر", "حذف اعتماد کاربر", "برداشتن اعتماد کاربر"):
        return ("remove", None)
    return None


def _parse_slowmode_command(text):
    value = normalize(text)
    if value in ("وضعیت حالت آهسته", "تنظیمات حالت آهسته"):
        return ("status", None)
    if value in ("خاموشی حالت آهسته", "خاموش کردن حالت آهسته", "حالت آهسته خاموش", "بازنشانی حالت آهسته"):
        return ("set", 0)
    match = re.fullmatch(r"تنظیم حالت آهسته\s+(\d+)(?:\s*(?:ثانیه|ثانیه‌ای))?", value)
    if not match:
        return None
    seconds = int(match.group(1))
    if not 3 <= seconds <= 300:
        return ("invalid", seconds)
    return ("set", seconds)


def _parse_ad_term_command(text):
    value = str(text or "").strip()
    if value in ("فهرست کلمات تبلیغاتی", "کلمات تبلیغاتی", "لیست واژه‌های تبلیغاتی"):
        return ("list", None)
    for prefix, action in (("افزودن کلمه تبلیغاتی ", "add"), ("ممنوع کردن عبارت تبلیغاتی ", "add"),
                           ("حذف کلمه تبلیغاتی ", "remove")):
        if value.startswith(prefix):
            return (action, value[len(prefix):].strip())
    return None

def _parse_duplicate_command(text):
    value = normalize(text)
    if value in ("وضعیت ضدتکرار", "تنظیمات ضدتکرار", "وضعیت پیام تکراری"):
        return ("status", None)
    if value in ("بازنشانی ضدتکرار", "ضدتکرار پیشفرض", "ضدتکرار پیش فرض"):
        return ("set", 20)
    match = re.fullmatch(r"تنظیم ضدتکرار\s+(\d+)(?:\s*(?:ثانیه|ثانیه‌ای))?", value)
    if not match:
        return None
    seconds = int(match.group(1))
    if not 5 <= seconds <= 120:
        return ("invalid", seconds)
    return ("set", seconds)


def _parse_filter_command(text):
    value = normalize(text)
    if value in ("وضعیت فیلترها","وضعیت فیلتر ها","وضعیت قفل‌ها","وضعیت قفل ها","فیلترها","فیلتر ها"):
        return "status", None
    if value in ("فعال سازی همه فیلترها","فعال‌سازی همه فیلترها","قفل همه","همه فیلترها روشن"):
        return "all_on", None
    if value in ("غیرفعال سازی همه فیلترها","غیرفعال‌سازی همه فیلترها","بازکردن همه","همه فیلترها خاموش"):
        return "all_off", None
    action = None
    remainder = value
    for pattern, selected in (
        (r"^(?:قفل|ببند|فعال کن|روشن کن|ممنوع کن)\s+","on"),
        (r"^(?:بازکردن|باز کردن|رفع قفل|آزاد کن|غیرفعال کن|خاموش کن)\s+","off"),
    ):
        match = re.match(pattern, value)
        if match:
            action, remainder = selected, value[match.end():].strip()
            break
    if action is None:
        match = re.match(r"^(.*?)\s+(?:رو|را)?\s*(?:قفل کن|ببند|فعال کن|روشن کن|باز کن|آزاد کن|غیرفعال کن|خاموش کن)$", value)
        if match:
            remainder = match.group(1).strip()
            action = "off" if any(x in value for x in ("باز کن","آزاد کن","غیرفعال کن","خاموش کن")) else "on"
    if action is None: return None
    remainder = re.sub(r"\s+(?:رو|را)$","",remainder).strip()
    for key, meta in RULES.items():
        if remainder == normalize(meta["label"]) or remainder in tuple(normalize(x) for x in meta["aliases"]):
            return action, key
    return None

def _read_flags(chat_id):
    return enabled_flags(get_group_settings(chat_id))

def _save_flags(chat_id, flags, actor_id=None):
    settings = get_group_settings(chat_id)
    previous = settings.get("moderation_filters") or {}
    changed = []
    for key, value in flags.items():
        old_value = bool(previous.get(key, DEFAULTS.get(key, True)))
        if old_value != bool(value):
            changed.append((key, old_value, bool(value)))
    settings["moderation_filters"] = dict(flags)
    set_group_settings(chat_id, settings)
    for key, old_value, new_value in changed:
        log_action(actor_id or "unknown", "group_setting_changed",
                   f"chat_id={chat_id}; key=moderation_filters.{key}; old={int(old_value)}; new={int(new_value)}")

def _status(flags):
    lines = ["🛡️ <b>مرکز حفاظت گروه | مسیح گارد</b>","━━━━━━━━━━━━━━━━━━"]
    for key, meta in RULES.items():
        lines.append(f"{'🟢' if flags.get(key, True) else '⚪'} {html.escape(meta['label'])}: {'فعال' if flags.get(key, True) else 'خاموش'}")
    return "\n".join(lines)

def handle_group_control_message(bot, message):
    chat = message.get("chat") or {}
    if chat.get("type") not in ("group","supergroup"): return False
    raw = str(message.get("text") or "").strip()
    if not raw: return False
    title = _parse_title(raw)
    command = _parse_filter_command(raw)
    flood_command = _parse_flood_command(raw)
    duplicate_command = _parse_duplicate_command(raw)
    ad_term_command = _parse_ad_term_command(raw)
    slowmode_command = _parse_slowmode_command(raw)
    media_lock_command = _parse_media_lock_command(raw)
    content_lock_command = _parse_content_lock_command(raw)
    spam_threshold_command = _parse_spam_threshold_command(raw)
    trusted_user_command = _parse_trusted_user_command(raw)
    ad_report = raw in ("گزارش تبلیغات", "گزارش تبلیغاتی", "آمار تبلیغات")
    ad_exemption_action = raw if raw in ("استثنا تبلیغات", "حذف استثنا تبلیغات", "فهرست استثنا تبلیغات") else None
    domain_command = _parse_domain_command(raw)
    group_lock_command = _parse_group_lock_command(raw)
    if title is None and command is None and flood_command is None and duplicate_command is None and ad_term_command is None and not ad_report and ad_exemption_action is None and slowmode_command is None and media_lock_command is None and content_lock_command is None and spam_threshold_command is None and trusted_user_command is None and domain_command is None and group_lock_command is None: return False
    chat_id = chat.get("id")
    sender = message.get("from") or message.get("from_user") or {}
    user_id = sender.get("id")
    if chat_id is None or user_id is None: return True
    if is_group_admin(bot,chat_id,user_id) is not True:
        _send(bot,chat_id,"⛔ تغییر تنظیمات حفاظتی فقط برای مالک یا مدیر تأییدشده همین گروه امکان‌پذیر است.")
        return True

    if group_lock_command is not None:
        action, enabled = group_lock_command
        settings = get_group_settings(chat_id)
        locked = _group_lock_status(settings)
        if action == "status":
            _send(
                bot, chat_id,
                "『 <b>MASIH GUARD</b> 』\\n🔐 <b>وضعیت قفل سراسری گروه</b>\\n"
                + ("🔴 گروه در حالت قفل است؛ ارسال اعضای عادی بسته است." if locked
                   else "🟢 گروه باز است؛ محدودیت سراسری توسط این ربات فعال نیست.")
                + "\\nفرمان‌ها: <code>قفل گروه</code> | <code>باز کردن گروه</code>",
            )
            return True
        if bool(enabled) == locked:
            _send(bot, chat_id, "ℹ️ " + ("قفل گروه از قبل فعال است." if enabled else "گروه از قبل باز است."))
            return True
        if not hasattr(bot, "get_chat") or not hasattr(bot, "set_chat_permissions"):
            _send(bot, chat_id, "⚠️ نسخه API بله این عملیات را در دسترس قرار نداده است.")
            return True
        try:
            chat_info = bot.get_chat(chat_id) or {}
            current = chat_info.get("permissions") or {}
            if not isinstance(current, dict):
                raise ValueError("Bale returned invalid group permissions")
            if enabled:
                snapshot = {key: bool(value) for key, value in current.items() if key.startswith("can_")}
                if not snapshot:
                    raise ValueError("Bale did not return current default permissions")
                updated = dict(current)
                for key in _GROUP_SEND_PERMISSIONS:
                    updated[key] = False
                # Persist the exact pre-lock defaults so unlock restores the group's prior state.
                settings["group_lock_previous_permissions"] = snapshot
                set_group_settings(chat_id, settings)
                try:
                    bot.set_chat_permissions(chat_id, updated)
                except Exception:
                    settings.pop("group_lock_previous_permissions", None)
                    set_group_settings(chat_id, settings)
                    raise
                result_text = "🔒 قفل سراسری فعال شد؛ ارسال پیام و رسانه برای اعضای عادی بسته شد. مدیران گروه همچنان طبق مجوز بله مدیریت می‌کنند."
            else:
                snapshot = settings.get("group_lock_previous_permissions")
                if not isinstance(snapshot, dict) or not snapshot:
                    raise ValueError("No saved pre-lock permissions are available")
                bot.set_chat_permissions(chat_id, snapshot)
                settings.pop("group_lock_previous_permissions", None)
                set_group_settings(chat_id, settings)
                result_text = "🔓 گروه باز شد؛ مجوزهای قبلی گروه دقیقاً بازیابی شدند."
            log_action(user_id, "group_global_lock_changed", f"chat_id={chat_id}; locked={int(bool(enabled))}")
            _send(bot, chat_id, "『 <b>MASIH GUARD</b> 』\\n" + result_text)
        except Exception:
            log.exception("Global group lock operation failed for chat %s", chat_id)
            _send(bot, chat_id, "⚠️ تغییر وضعیت گروه انجام نشد؛ مجوزهای ربات و پشتیبانی setChatPermissions در بله را بررسی کنید. تنظیمات قبلی حفظ شدند.")
        return True

    if spam_threshold_command is not None:
        action, key, count, default, minimum, maximum, label = spam_threshold_command
        settings = get_group_settings(chat_id)
        limits = dict(settings.get("moderation_spam_limits") or {})
        current = limits.get(key, default)
        if action == "status":
            _send(bot, chat_id, f"『 <b>MASIH GUARD</b> 』\\n⚙️ حد ضد{label}: <b>{current}</b> مورد در هر پیام\\n"
                  f"بازه مجاز: {minimum} تا {maximum}\\n"
                  f"نمونه تنظیم: <code>تنظیم ضد{label} {minimum}</code>")
            return True
        if action == "invalid":
            _send(bot, chat_id, f"⚠️ حد ضد{label} باید بین {minimum} تا {maximum} باشد.")
            return True
        limits[key] = count
        settings["moderation_spam_limits"] = limits
        set_group_settings(chat_id, settings)
        log_action(user_id, "group_spam_threshold_changed", f"chat_id={chat_id}; type={key}; threshold={count}")
        _send(bot, chat_id, f"✅ حد تشخیص {label} انبوه روی <b>{count}</b> مورد تنظیم شد.")
        return True

    if content_lock_command is not None:
        action, content_key, enabled = content_lock_command
        settings = get_group_settings(chat_id)
        locks = dict(settings.get("moderation_media_locks") or {})
        labels = {"forward": "پیام فورواردی", "location": "موقعیت مکانی", "contact": "مخاطب"}
        if action == "status":
            active = [labels[key] for key, value in locks.items() if key in labels and value]
            _send(bot, chat_id, "『 <b>MASIH GUARD</b> 』\n🔐 <b>قفل‌های محتوایی</b>\n"
                  + ("موارد قفل‌شده: " + "، ".join(active) if active else "هیچ قفل محتوایی فعالی وجود ندارد."))
            return True
        locks[content_key] = bool(enabled)
        settings["moderation_media_locks"] = locks
        set_group_settings(chat_id, settings)
        log_action(user_id, "group_content_lock_changed", f"chat_id={chat_id}; type={content_key}; enabled={enabled}")
        _send(bot, chat_id, f"✅ قفل <b>{labels[content_key]}</b> {'فعال شد' if enabled else 'برداشته شد'}.")
        return True

    if media_lock_command is not None:
        action, media_key, enabled = media_lock_command
        settings = get_group_settings(chat_id)
        locks = dict(settings.get("moderation_media_locks") or {})
        labels = {"photo": "عکس", "video": "ویدیو", "file": "فایل", "sticker": "استیکر", "gif": "گیف"}
        if action == "status":
            active = [labels[key] for key, value in locks.items() if key in labels and value]
            _send(bot, chat_id, "『 <b>MASIH GUARD</b> 』\n📎 <b>قفل رسانه‌های گروه</b>\n"
                  + ("موارد قفل‌شده: " + "، ".join(active) if active else "هیچ نوع رسانه‌ای قفل نیست.")
                  + "\nبرای نمونه: <code>قفل عکس</code> یا <code>باز کردن قفل عکس</code>")
            return True
        locks[media_key] = bool(enabled)
        settings["moderation_media_locks"] = locks
        set_group_settings(chat_id, settings)
        log_action(user_id, "group_media_lock_changed", f"chat_id={chat_id}; media={media_key}; enabled={enabled}")
        _send(bot, chat_id, f"✅ قفل ارسال <b>{labels[media_key]}</b> {'فعال شد' if enabled else 'برداشته شد'}.")
        return True

    if trusted_user_command is not None:
        action, _ = trusted_user_command
        settings = get_group_settings(chat_id)
        trusted = [str(item) for item in (settings.get("moderation_trusted_users") or [])]
        if action == "list":
            _send(bot, chat_id, "📋 <b>کاربران معتمد این گروه</b>\n"
                  + ("\n".join(f"• <code>{html.escape(item)}</code>" for item in trusted) if trusted else "فهرست خالی است."))
            return True
        reply = message.get("reply_to_message") or message.get("reply_to") or {}
        target = reply.get("from") or reply.get("from_user") or {}
        target_id = target.get("id")
        if target_id is None:
            _send(bot, chat_id, "⚠️ برای اعتماد یا لغو اعتماد، روی پیام کاربر موردنظر ریپلای کنید.")
            return True
        target_id = str(target_id)
        if target_id == str(user_id):
            _send(bot, chat_id, "⚠️ نمی‌توانید خودتان را به فهرست کاربران معتمد اضافه کنید.")
            return True
        if action == "add":
            if target_id not in trusted:
                if len(trusted) >= 100:
                    _send(bot, chat_id, "⚠️ سقف ۱۰۰ کاربر معتمد برای این گروه تکمیل شده است.")
                    return True
                trusted.append(target_id)
            response = "به فهرست کاربران معتمد افزوده شد."
        else:
            trusted = [item for item in trusted if item != target_id]
            response = "از فهرست کاربران معتمد حذف شد."
        settings["moderation_trusted_users"] = trusted
        set_group_settings(chat_id, settings)
        log_action(user_id, "group_trusted_user_changed", f"chat_id={chat_id}; target={target_id}; action={action}")
        _send(bot, chat_id, f"✅ کاربر <code>{html.escape(target_id)}</code> {response} این استثنا فقط محدودیت‌های سرعت ارسال را دور می‌زند؛ فیلترهای محتوایی همچنان فعال‌اند.")
        return True

    if slowmode_command is not None:
        action, seconds = slowmode_command
        settings = get_group_settings(chat_id)
        if action == "invalid":
            _send(bot, chat_id, "⚠️ فاصله حالت آهسته باید بین ۳ تا ۳۰۰ ثانیه باشد.")
            return True
        if action == "status":
            current = int(settings.get("moderation_slowmode_seconds", 0) or 0)
            shown = str(current).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
            _send(bot, chat_id,
                  "『 <b>MASIH GUARD</b> 』\n⏱ <b>وضعیت حالت آهسته</b>\n"
                  f"وضعیت: <b>{'خاموش' if current == 0 else 'فعال'}</b>\n"
                  f"فاصله مجاز بین پیام‌ها: <b>{shown}</b> ثانیه\n"
                  "تنظیم: <code>تنظیم حالت آهسته ۱۰</code> | خاموش: <code>خاموشی حالت آهسته</code>")
            return True
        settings["moderation_slowmode_seconds"] = seconds
        set_group_settings(chat_id, settings)
        log_action(user_id, "group_slowmode_changed", f"chat_id={chat_id}; seconds={seconds}")
        if seconds == 0:
            _send(bot, chat_id, "✅ حالت آهسته این گروه خاموش شد.")
        else:
            shown = str(seconds).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
            _send(bot, chat_id, f"✅ حالت آهسته فعال شد؛ هر عضو پس از هر پیام باید <b>{shown}</b> ثانیه صبر کند. مدیران گروه مستثنا هستند.")
        return True
    if ad_exemption_action is not None:
        settings = get_group_settings(chat_id)
        exempt = list(settings.get("moderation_ad_exempt_users") or [])
        if ad_exemption_action == "فهرست استثنا تبلیغات":
            _send(bot, chat_id, "📋 <b>استثناهای تبلیغاتی:</b> " + (", ".join(html.escape(str(item)) for item in exempt) if exempt else "موردی ثبت نشده است."))
            return True
        reply = message.get("reply_to_message") or message.get("reply_to") or {}
        target = reply.get("from") or reply.get("from_user") or {}
        target_id = target.get("id")
        if target_id is None:
            _send(bot, chat_id, "⚠️ برای مدیریت استثنای تبلیغات، روی پیام شخص موردنظر ریپلای کنید.")
            return True
        target_id = str(target_id)
        if ad_exemption_action == "استثنا تبلیغات":
            if target_id not in exempt:
                if len(exempt) >= 50:
                    _send(bot, chat_id, "⚠️ سقف ۵۰ کاربر برای استثنای تبلیغات تکمیل شده است.")
                    return True
                exempt.append(target_id)
            response = "کاربر از فیلتر تبلیغات مستثنا شد."
        else:
            exempt = [item for item in exempt if str(item) != target_id]
            response = "استثنای تبلیغات کاربر حذف شد."
        settings["moderation_ad_exempt_users"] = exempt
        set_group_settings(chat_id, settings)
        log_action(user_id, "group_ad_exemption_changed", f"chat_id={chat_id}; target={target_id}; action={ad_exemption_action}")
        _send(bot, chat_id, "✅ " + response + " سایر فیلترهای امنیتی همچنان فعال می‌مانند.")
        return True
    if ad_report:
        from moderation_service import _advertising_report_text
        _send(bot, chat_id, _advertising_report_text(chat_id))
        return True
    if ad_term_command is not None:
        action, term = ad_term_command
        settings = get_group_settings(chat_id)
        terms = list(settings.get("moderation_ad_terms") or [])
        if action == "list":
            if not terms:
                _send(bot, chat_id, "📋 هنوز واژه تبلیغاتی سفارشی ثبت نشده است.")
            else:
                _send(bot, chat_id, "📋 <b>واژه‌های تبلیغاتی سفارشی</b>\\n" +
                      "\\n".join(f"• <code>{html.escape(item)}</code>" for item in terms))
            return True
        term = str(term or "").strip()
        if len(term) < 2 or len(term) > 40 or any(ord(ch) < 32 for ch in term):
            _send(bot, chat_id, "⚠️ عبارت باید بین ۲ تا ۴۰ نویسه باشد.")
            return True
        key = normalize(term)
        existing = {normalize(item): item for item in terms}
        if action == "add":
            if key in existing:
                _send(bot, chat_id, "ℹ️ این عبارت از قبل ثبت شده است.")
                return True
            if len(terms) >= 30:
                _send(bot, chat_id, "⚠️ هر گروه حداکثر ۳۰ عبارت تبلیغاتی سفارشی می‌تواند داشته باشد.")
                return True
            terms.append(term)
            result = "به فهرست تبلیغات ممنوع افزوده شد."
        else:
            if key not in existing:
                _send(bot, chat_id, "ℹ️ این عبارت در فهرست ثبت نشده است.")
                return True
            terms = [item for item in terms if normalize(item) != key]
            result = "از فهرست تبلیغات ممنوع حذف شد."
        settings["moderation_ad_terms"] = terms
        set_group_settings(chat_id, settings)
        log_action(user_id, "group_ad_term_changed", f"chat_id={chat_id}; action={action}; term={term[:40]}")
        _send(bot, chat_id, f"✅ عبارت «{html.escape(term)}» {result}")
        return True
    if domain_command is not None:
        action, raw_domain = domain_command
        settings = get_group_settings(chat_id)
        domains = list(settings.get("moderation_allowed_domains") or [])
        if action == "list":
            if not domains:
                _send(bot, chat_id, "📋 <b>دامنه مجاز ثبت نشده است.</b>\nبرای افزودن: <code>مجاز کردن دامنه example.com</code>")
            else:
                items = "\n".join(f"• <code>{html.escape(item)}</code>" for item in domains)
                _send(bot, chat_id, "🌐 <b>دامنه‌های مجاز این گروه</b>\n" + items)
            return True
        domain = _normalize_domain(raw_domain)
        if not domain:
            _send(bot, chat_id, "⚠️ دامنه معتبر نیست. فقط نام دامنه مانند <code>example.com</code> را ارسال کنید.")
            return True
        if action == "add":
            if domain in domains:
                _send(bot, chat_id, f"ℹ️ دامنه <code>{html.escape(domain)}</code> از قبل مجاز است.")
                return True
            if len(domains) >= 30:
                _send(bot, chat_id, "⚠️ فهرست هر گروه حداکثر ۳۰ دامنه دارد.")
                return True
            domains.append(domain)
            result_text = "به فهرست دامنه‌های مجاز افزوده شد."
        else:
            if domain not in domains:
                _send(bot, chat_id, f"ℹ️ دامنه <code>{html.escape(domain)}</code> در فهرست نیست.")
                return True
            domains.remove(domain)
            result_text = "از فهرست دامنه‌های مجاز حذف شد."
        settings["moderation_allowed_domains"] = domains
        set_group_settings(chat_id, settings)
        log_action(user_id, "group_allowed_domain_changed", f"chat_id={chat_id}; domain={domain}; action={action}")
        _send(bot, chat_id, f"✅ دامنه <code>{html.escape(domain)}</code> {result_text}")
        return True
    if duplicate_command is not None:
        action, seconds = duplicate_command
        settings = get_group_settings(chat_id)
        if action == "invalid":
            _send(bot, chat_id, "⚠️ بازه مجاز ضدتکرار ۵ تا ۱۲۰ ثانیه است. نمونه: <code>تنظیم ضدتکرار ۳۰</code>")
            return True
        if action == "status":
            current = int(settings.get("moderation_duplicate_window_seconds", 20))
            enabled = bool((settings.get("moderation_filters") or {}).get("duplicate", True))
            _send(bot, chat_id,
                  "🛡️ <b>تنظیمات ضدتکرار مسیح گارد</b>\\n"
                  f"وضعیت: <b>{'فعال' if enabled else 'خاموش'}</b>\\n"
                  f"بازه تشخیص: <b>{str(current).translate(str.maketrans('0123456789','۰۱۲۳۴۵۶۷۸۹'))}</b> ثانیه\\n"
                  "تغییر: <code>تنظیم ضدتکرار ۳۰</code>")
            return True
        settings["moderation_duplicate_window_seconds"] = seconds
        filters = dict(settings.get("moderation_filters") or {})
        filters["duplicate"] = True
        settings["moderation_filters"] = filters
        set_group_settings(chat_id, settings)
        log_action(user_id, "group_duplicate_window_changed", f"chat_id={chat_id}; seconds={seconds}")
        shown = str(seconds).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        _send(bot, chat_id, f"✅ بازه ضدتکرار روی <b>{shown}</b> ثانیه تنظیم شد و فیلتر فعال است.")
        return True
    if flood_command is not None:
        action, limit, window = flood_command
        settings = get_group_settings(chat_id)
        if action == "invalid":
            _send(bot, chat_id, "⚠️ بازه مجاز: ۳ تا ۲۰ پیام در ۵ تا ۳۰ ثانیه است. نمونه: <code>تنظیم ضدفلود ۵ ۱۰</code>")
            return True
        if action == "status":
            current_limit = int(settings.get("moderation_flood_limit", 8))
            current_window = int(settings.get("moderation_flood_window_seconds", 6))
            extra = settings.get("moderation_extra_filters") or {}
            enabled = bool(extra.get("flood", (settings.get("moderation_filters") or {}).get("flood", True)))
            _send(bot, chat_id,
                  "🛡️ <b>تنظیمات ضدفلود مسیح گارد</b>\n"
                  f"وضعیت: <b>{'فعال' if enabled else 'خاموش'}</b>\n"
                  f"حد مجاز: <b>{current_limit}</b> پیام\n"
                  f"بازه زمانی: <b>{current_window}</b> ثانیه\n"
                  "برای تغییر: <code>تنظیم ضدفلود ۵ ۱۰</code>")
            return True
        settings["moderation_flood_limit"] = limit
        settings["moderation_flood_window_seconds"] = window
        filters = dict(settings.get("moderation_filters") or {})
        filters["flood"] = True
        settings["moderation_filters"] = filters
        extra = settings.get("moderation_extra_filters")
        if isinstance(extra, dict):
            extra = dict(extra)
            extra["flood"] = True
            settings["moderation_extra_filters"] = extra
        set_group_settings(chat_id, settings)
        log_action(user_id, "group_flood_limit_changed",
                   f"chat_id={chat_id}; limit={limit}; window={window}")
        _send(bot, chat_id,
              "✅ <b>تنظیم ضدفلود ذخیره شد.</b>\n"
              f"حد مجاز: <b>{str(limit).translate(str.maketrans('0123456789','۰۱۲۳۴۵۶۷۸۹'))}</b> پیام در "
              f"<b>{str(window).translate(str.maketrans('0123456789','۰۱۲۳۴۵۶۷۸۹'))}</b> ثانیه")
        return True
    if title is not None:
        if not title:
            _send(bot,chat_id,"✏️ <b>ساختار فرمان صحیح</b>\nنمونه: <code>اسم گروه رو عوض کن به گروه دوستان</code>")
            return True
        if len(title)>128:
            _send(bot,chat_id,"⚠️ نام انتخاب‌شده بیش از حد مجاز است. عنوان گروه باید حداکثر ۱۲۸ نویسه داشته باشد.")
            return True
        try:
            bot.set_chat_title(chat_id,title)
            _send(bot,chat_id,f"✅ <b>نام گروه با موفقیت به‌روزرسانی شد.</b>\nعنوان جدید: <b>{html.escape(title)}</b>")
        except Exception:
            _send(bot,chat_id,"⚠️ تغییر نام گروه انجام نشد. بررسی کنید ربات در این گروه مجوز «تغییر اطلاعات گروه» را داشته باشد.")
        return True
    action,key=command
    flags=_read_flags(chat_id)
    if action=="status":
        _send(bot,chat_id,_status(flags))
        return True
    if action in ("all_on","all_off"):
        flags={name:(action=="all_on") for name in RULES}
        if action == "all_off":
            flags["profanity"] = True
        _save_flags(chat_id,flags,user_id)
        message = ("همه فیلترها اکنون فعال‌اند." if action=="all_on"
                   else "همه فیلترها به‌جز فیلتر فحاشی خاموش شدند؛ فیلتر فحاشی همیشه فعال می‌ماند.")
        _send(bot,chat_id,f"✅ وضعیت فیلترهای حفاظتی به‌روزرسانی شد. {message}")
        return True
    if key == "profanity" and action == "off":
        _send(bot,chat_id,"🔒 فیلتر فحاشی جزو حفاظت‌های اجباری مسیح گارد است و امکان خاموش‌کردنش وجود ندارد.")
        return True
    flags[key]=(action=="on")
    _save_flags(chat_id,flags,user_id)
    _send(bot,chat_id,f"{'🔒' if action=='on' else '🔓'} فیلتر <b>{html.escape(RULES[key]['label'])}</b> "+("فعال شد." if action=="on" else "غیرفعال شد."))
    return True
