"""Correlated, privacy-conscious runtime incident references."""
import logging
import uuid
import html

from database import log_action

logger = logging.getLogger("masih-guard-incidents")


def record_incident(component, exc, chat_id=None, actor_id=None):
    """Log an exception with a short reference and persist minimal audit metadata."""
    reference = uuid.uuid4().hex[:10].upper()
    logger.error(
        "INCIDENT %s component=%s chat_id=%s exception_type=%s",
        reference, str(component)[:80], str(chat_id or "")[:40], type(exc).__name__,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    try:
        log_action(
            actor_id or "system",
            "system_incident",
            f"reference={reference}; component={str(component)[:80]}; chat_id={str(chat_id or '')[:40]}; type={type(exc).__name__}",
        )
    except Exception:
        logger.error("Could not persist incident reference %s", reference)
    return reference


def recent_incidents(limit=10):
    from database import connect
    limit = max(1, min(int(limit), 25))
    with connect() as db:
        rows = db.execute(
            "SELECT detail,created_at FROM audit_logs WHERE action='system_incident' ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    if not rows:
        return "✅ هنوز رخداد خطای ثبت‌شده‌ای در سامانه وجود ندارد."
    lines = ["🧾 <b>رخدادهای فنی اخیر MASIH GUARD</b>", "━━━━━━━━━━━━━━━━━━"]
    for row in rows:
        fields = {}
        for part in str(row["detail"] or "").split("; "):
            if "=" in part:
                key, value = part.split("=", 1)
                fields[key] = value
        stamp = str(row["created_at"] or "").replace("T", " ")[:16]
        lines.append(
            f"• <code>{fields.get('reference', 'نامشخص')}</code> | "
            f"{fields.get('component', 'بخش نامشخص')} | "
            f"{html.escape(fields.get('type', 'خطا'))} | {html.escape(stamp)}"
        )
    lines.append("\\nبرای بررسی جزئیات فنی، شناسه رخداد را در گزارش اجرای هاست جست‌وجو کنید.")
    return "\\n".join(lines)
