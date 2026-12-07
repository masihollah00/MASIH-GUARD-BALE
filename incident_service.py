"""Correlated, privacy-conscious runtime incident references."""
import logging
import uuid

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
