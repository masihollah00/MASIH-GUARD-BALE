"""Channel post moderation and owner-only channel operations for Bale."""
import logging
from moderation_service import _ADULT_TERMS, _BAD_LANGUAGE, _AD_TERMS, _URL_RE, _norm

log=logging.getLogger("masih-channel")

def handle_channel_post(bot,post):
    chat=post.get("chat") or {}
    chat_id=chat.get("id")
    if not chat_id:return False
    text=(post.get("text") or post.get("caption") or "").strip()
    normalized=_norm(text)
    reason=None
    if normalized and any(term in normalized for term in _ADULT_TERMS):reason="محتوای نامناسب"
    elif normalized and any(term in normalized for term in _BAD_LANGUAGE):reason="توهین و الفاظ نامناسب"
    elif normalized and (_URL_RE.search(normalized) or any(term in normalized for term in _AD_TERMS)):reason="تبلیغات و لینک غیرمجاز"
    if reason is None and (post.get("photo") or post.get("video") or post.get("animation")):
        try:
            from vision_moderation import inspect_message
            if inspect_message(bot,post):reason="محتوای تصویری نامناسب"
        except Exception:
            log.exception("Channel media screening failed")
    if reason is None:return False
    message_id=post.get("message_id") or post.get("id")
    try:
        bot.delete_message(chat_id,message_id)
        log.info("Removed channel post %s from %s: %s",message_id,chat_id,reason)
    except Exception:
        log.exception("Cannot remove channel post; check bot administrator delete permission")
    return True

def owner_channel_command(bot,chat_id,text):
    """Run a small set of explicit channel operations from the owner's private chat."""
    parts=text.strip().split(maxsplit=2)
    command=parts[0].split("@",1)[0].lower()
    if command=="/channel_info" and len(parts)>=2:
        info=bot.get_chat(parts[1])
        title=info.get("title") or info.get("first_name") or parts[1]
        username=info.get("username") or "ندارد"
        kind=info.get("type") or "نامشخص"
        cid=info.get("id") or parts[1]
        bot.send_message(chat_id,f"📢 <b>اطلاعات کانال</b>\nنام: {title}\nشناسه: <code>{cid}</code>\nشناسه کاربری: @{username if username!='ندارد' else username}\nنوع: {kind}",parse_mode="HTML")
        return True
    if command=="/channel_post" and len(parts)>=3 and "|" in parts[2]:
        target,body=parts[2].split("|",1)
        target=target.strip();body=body.strip()
        if not body:bot.send_message(chat_id,"متن پست خالی است.");return True
        sent=bot.send_message(target,body)
        mid=(sent or {}).get("message_id","ثبت شد")
        bot.send_message(chat_id,f"✅ ارسال پست به {target} انجام شد. شناسه پیام: {mid}")
        return True
    if command=="/channel_delete" and len(parts)>=3:
        target,mid=parts[1],parts[2]
        if not mid.isdigit():bot.send_message(chat_id,"شناسه پیام باید عددی باشد.");return True
        bot.delete_message(target,int(mid));bot.send_message(chat_id,"✅ درخواست حذف پست به بله ارسال شد.")
        return True
    if command=="/channel_pin" and len(parts)>=3:
        target,mid=parts[1],parts[2]
        if not mid.isdigit():bot.send_message(chat_id,"شناسه پیام باید عددی باشد.");return True
        bot.pin_chat_message(target,int(mid),disable_notification=True)
        bot.send_message(chat_id,"✅ درخواست سنجاق پست انجام شد.")
        return True
    if command=="/channel_unpin" and len(parts)>=2:
        target=parts[1];mid=int(parts[2]) if len(parts)>=3 and parts[2].isdigit() else None
        bot.unpin_chat_message(target,mid);bot.send_message(chat_id,"✅ درخواست برداشتن سنجاق انجام شد.")
        return True
    return False
