"""Tenant, workflow, CRM, scheduling and enterprise controls for MASIH GUARD.

All records are scoped to a Bale group. Owner-only reseller and license operations
are separated from per-group administrator controls. Scheduled posts are dispatched
from the polling loop, so due announcements are checked even when the group is quiet.
"""
import html
import json
import logging
import re
from datetime import datetime, timezone

from config import OWNER_ID, OWNER_USERNAME
from database import connect, get_group_settings, set_group_settings, log_action
from moderation_service import is_group_admin

log = logging.getLogger("masih-guard-enterprise")
_READY = False
GROUP_TYPES = ("group", "supergroup")
MAX_TEXT = 2500


def _now():
    return datetime.now(timezone.utc).isoformat()


def _ensure():
    global _READY
    if _READY:
        return
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mg_enterprise_resellers(
            user_id TEXT PRIMARY KEY, added_by TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mg_reseller_requests(
            id INTEGER PRIMARY KEY AUTOINCREMENT, reseller_id TEXT NOT NULL,
            chat_id TEXT NOT NULL, days INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL,
            reviewed_at TEXT, reviewed_by TEXT
        );
        CREATE TABLE IF NOT EXISTS mg_group_schedules(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            creator_id TEXT NOT NULL, body TEXT NOT NULL, due_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_mg_schedule_due
            ON mg_group_schedules(status,due_at);
        CREATE TABLE IF NOT EXISTS mg_group_faq(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            question TEXT NOT NULL, answer TEXT NOT NULL, created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_mg_faq_chat ON mg_group_faq(chat_id);
        CREATE TABLE IF NOT EXISTS mg_group_rules(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            trigger_text TEXT NOT NULL, response_text TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1, created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mg_group_cases(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            actor_id TEXT NOT NULL, body TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mg_group_setting_versions(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            actor_id TEXT NOT NULL, settings_json TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_mg_setting_versions
            ON mg_group_setting_versions(chat_id,id DESC);
        CREATE TABLE IF NOT EXISTS mg_group_feature_usage(
            chat_id TEXT NOT NULL, feature TEXT NOT NULL, usage_count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL, PRIMARY KEY(chat_id,feature)
        );
        CREATE TABLE IF NOT EXISTS mg_group_notifications(
            id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL,
            body TEXT NOT NULL, created_at TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0
        );
        """)
    _READY = True


def _owner(actor):
    username = str(actor.get("username") or actor.get("user_name") or "").lstrip("@").casefold()
    return bool((OWNER_ID and str(actor.get("id")) == str(OWNER_ID)) or
                (OWNER_USERNAME and username == str(OWNER_USERNAME).lstrip("@").casefold()))


def _send(bot, chat_id, body):
    return bot.send_message(chat_id, body, parse_mode="HTML")


def _admin(bot, chat_id, uid):
    try:
        return is_group_admin(bot, chat_id, uid) is True
    except Exception:
        return False


def _notify(chat_id, body):
    with connect() as db:
        db.execute(
            "INSERT INTO mg_group_notifications(chat_id,body,created_at) VALUES(?,?,?)",
            (str(chat_id), str(body)[:500], _now()),
        )


def _feature_key(text):
    if text.startswith(("داشبورد سازمانی گروه", "گزارش رشد گروه", "آمار قابلیت‌ها")):
        return "analytics"
    if text.startswith(("ثبت پرسش ", "پرسش ")):
        return "faq"
    if text.startswith(("ثبت قانون ", "حذف قوانین خودکار")):
        return "rules"
    if text.startswith(("زمان‌بندی پیام ", "فهرست پیام‌های زمان‌بندی‌شده")):
        return "schedule"
    if text.startswith(("ثبت پرونده ", "پرونده‌های گروه")):
        return "cases"
    if text.startswith("تنظیم برند گروه "):
        return "branding"
    return ""


def _save_version(chat_id, actor_id):
    snapshot = get_group_settings(chat_id)
    if not isinstance(snapshot, dict):
        snapshot = {}
    with connect() as db:
        db.execute(
            "INSERT INTO mg_group_setting_versions(chat_id,actor_id,settings_json,created_at) VALUES(?,?,?,?)",
            (str(chat_id), str(actor_id), json.dumps(snapshot, ensure_ascii=False), _now()),
        )


def _group_dashboard(chat_id, title):
    settings = get_group_settings(chat_id)
    if isinstance(settings, dict):
        title = settings.get("custom_group_brand") or title
    with connect() as db:
        members = db.execute(
            "SELECT COUNT(*) n,COALESCE(SUM(message_count),0) msgs FROM mg_group_members WHERE chat_id=?",
            (str(chat_id),),
        ).fetchone()
        schedules = db.execute(
            "SELECT COUNT(*) n FROM mg_group_schedules WHERE chat_id=? AND status='pending'",
            (str(chat_id),),
        ).fetchone()
        faqs = db.execute("SELECT COUNT(*) n FROM mg_group_faq WHERE chat_id=?", (str(chat_id),)).fetchone()
        rules = db.execute("SELECT COUNT(*) n FROM mg_group_rules WHERE chat_id=? AND enabled=1", (str(chat_id),)).fetchone()
        cases = db.execute("SELECT COUNT(*) n FROM mg_group_cases WHERE chat_id=? AND status='open'", (str(chat_id),)).fetchone()
        features = db.execute(
            "SELECT feature,usage_count FROM mg_group_feature_usage WHERE chat_id=? ORDER BY usage_count DESC LIMIT 5",
            (str(chat_id),),
        ).fetchall()
    top = "\n".join("• {}: {}".format(html.escape(str(x["feature"])), int(x["usage_count"])) for x in features) or "• هنوز داده‌ای ثبت نشده"
    return (
        "🏢 <b>داشبورد سازمانی گروه</b>\n━━━━━━━━━━━━━━━━━━\n"
        "گروه: <b>{}</b>\nاعضای ثبت‌شده: <b>{}</b>\nپیام‌های ثبت‌شده: <b>{}</b>\n"
        "پیام‌های زمان‌بندی‌شده: <b>{}</b>\nپرسش‌های متداول: <b>{}</b>\n"
        "قوانین پاسخ خودکار: <b>{}</b>\nپرونده‌های باز: <b>{}</b>\n\n"
        "<b>استفاده از قابلیت‌ها</b>\n{}"
    ).format(html.escape(str(title or "گروه")), int(members["n"] or 0), int(members["msgs"] or 0),
             int(schedules["n"] or 0), int(faqs["n"] or 0), int(rules["n"] or 0),
             int(cases["n"] or 0), top)


def run_due_scheduled_messages(bot, limit=10):
    """Send due group announcements; safe to call repeatedly from the polling loop."""
    try:
        _ensure()
        now = _now()
        with connect() as db:
            rows = db.execute(
                "SELECT id,chat_id,body FROM mg_group_schedules WHERE status='pending' AND due_at<=? ORDER BY due_at,id LIMIT ?",
                (now, max(1, min(int(limit), 25))),
            ).fetchall()
            for row in rows:
                # Claim before network I/O to avoid duplicate sends from overlapping poll callbacks.
                db.execute("UPDATE mg_group_schedules SET status='sending' WHERE id=? AND status='pending'", (row["id"],))
        for row in rows:
            try:
                bot.send_message(row["chat_id"], "📢 <b>پیام زمان‌بندی‌شده</b>\n" + html.escape(row["body"]), parse_mode="HTML")
                status = "sent"
            except Exception:
                log.exception("Scheduled message %s failed", row["id"])
                status = "failed"
            with connect() as db:
                db.execute("UPDATE mg_group_schedules SET status=? WHERE id=?", (status, row["id"]))
    except Exception:
        log.exception("Scheduled message dispatcher failed")


def _owner_commands(bot, chat_id, actor, text):
    uid = actor.get("id")
    if text == "مرکز سازمانی":
        with connect() as db:
            groups = db.execute("SELECT COUNT(*) n FROM groups").fetchone()["n"]
            users = db.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
            reps = db.execute("SELECT COUNT(*) n FROM mg_enterprise_resellers").fetchone()["n"]
            pending = db.execute("SELECT COUNT(*) n FROM mg_support_tickets WHERE status IN ('open','in_review')").fetchone()["n"] if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mg_support_tickets'").fetchone() else 0
        _send(bot, chat_id, "🏛 <b>مرکز سازمانی MASIH GUARD</b>\nگروه‌ها: {}\nحساب‌ها: {}\nنمایندگان: {}\nدرخواست‌های پشتیبانی باز: {}".format(groups, users, reps, pending))
        return True
    if text == "گزارش مشتریان":
        with connect() as db:
            rows = db.execute("SELECT user_id,username,first_name,created_at,access_until FROM users ORDER BY created_at DESC LIMIT 20").fetchall()
        body = ["👥 <b>CRM مشتریان | ۲۰ حساب اخیر</b>"]
        body.extend("• {} | {} | عضویت: {}".format(html.escape(str(r["first_name"] or r["username"] or r["user_id"])), html.escape(str(r["user_id"])), html.escape(str(r["access_until"] or "بدون اشتراک")[:10])) for r in rows)
        _send(bot, chat_id, "\n".join(body))
        return True
    if text == "پنل نمایندگان":
        with connect() as db:
            rows = db.execute("SELECT user_id,created_at FROM mg_enterprise_resellers ORDER BY created_at DESC LIMIT 40").fetchall()
        _send(bot, chat_id, "🤝 <b>پنل نمایندگان</b>\n" + ("\n".join("• <code>{}</code>".format(html.escape(str(r["user_id"]))) for r in rows) or "هنوز نماینده‌ای ثبت نشده است.") + "\n\nافزودن: <code>افزودن نماینده شناسه</code>\nحذف: <code>حذف نماینده شناسه</code>")
        return True
    if text == "درخواست‌های نمایندگان":
        with connect() as db:
            rows = db.execute("SELECT id,reseller_id,chat_id,days FROM mg_reseller_requests WHERE status='pending' ORDER BY id LIMIT 30").fetchall()
        body = ["📨 <b>درخواست‌های باز نمایندگان</b>"]
        body.extend("#{} | نماینده {} | گروه {} | {} روز".format(r["id"], r["reseller_id"], r["chat_id"], r["days"]) for r in rows)
        _send(bot, chat_id, "\n".join(body) if rows else "درخواست بازی وجود ندارد.")
        return True
    match_request = re.fullmatch(r"(?:تأیید|تایید) تمدید (?:درخواست )?(\d+)", text)
    if match_request:
        request_id = int(match_request.group(1))
        with connect() as db:
            row = db.execute("SELECT chat_id,days,status FROM mg_reseller_requests WHERE id=?", (request_id,)).fetchone()
        if not row or row["status"] != "pending":
            _send(bot, chat_id, "درخواست باز و معتبری پیدا نشد.")
            return True
        try:
            from database import grant_group_access
            until = grant_group_access(row["chat_id"], row["days"])
        except Exception:
            _send(bot, chat_id, "تمدید انجام نشد؛ گروه باید قبلاً ثبت شده باشد.")
            return True
        with connect() as db:
            db.execute("UPDATE mg_reseller_requests SET status='approved',reviewed_at=?,reviewed_by=? WHERE id=?", (_now(), str(uid), request_id))
        _send(bot, chat_id, "✅ درخواست #{} تأیید شد؛ اعتبار گروه تا {} تمدید شد.".format(request_id, until.isoformat()[:10]))
        return True
    match_request = re.fullmatch(r"رد درخواست نماینده (\d+)", text)
    if match_request:
        with connect() as db:
            cur = db.execute("UPDATE mg_reseller_requests SET status='rejected',reviewed_at=?,reviewed_by=? WHERE id=? AND status='pending'", (_now(), str(uid), int(match_request.group(1))))
        _send(bot, chat_id, "درخواست رد شد." if cur.rowcount else "درخواست باز پیدا نشد.")
        return True
    match = re.fullmatch(r"(افزودن نماینده|حذف نماینده)\s+(\d+)", text)
    if match:
        target = match.group(2)
        with connect() as db:
            if match.group(1) == "افزودن نماینده":
                db.execute("INSERT INTO mg_enterprise_resellers(user_id,added_by,created_at) VALUES(?,?,?) ON CONFLICT(user_id) DO NOTHING", (target, str(uid), _now()))
            else:
                db.execute("DELETE FROM mg_enterprise_resellers WHERE user_id=?", (target,))
        log_action(uid, "reseller_access_change", "target={}; action={}".format(target, match.group(1)))
        _send(bot, chat_id, "✅ دسترسی نماینده به‌روزرسانی شد.")
        return True
    match = re.fullmatch(r"(?:تمدید لایسنس گروه|لایسنس گروه)\s+(-?\d+)\s+(\d{1,4})", text)
    if match:
        group_id, days = match.group(1), int(match.group(2))
        if not 1 <= days <= 3650:
            _send(bot, chat_id, "مدت لایسنس باید بین ۱ تا ۳۶۵۰ روز باشد.")
            return True
        with connect() as db:
            exists = db.execute("SELECT 1 FROM groups WHERE chat_id=?", (group_id,)).fetchone()
        if not exists:
            _send(bot, chat_id, "گروه ثبت نشده است؛ ابتدا ربات باید در آن گروه فعالیت داشته باشد.")
            return True
        from database import grant_group_access
        until = grant_group_access(group_id, days)
        log_action(uid, "enterprise_group_license", "chat_id={}; days={}".format(group_id, days))
        _send(bot, chat_id, "✅ اعتبار گروه تا <code>{}</code> تمدید شد.".format(html.escape(until.isoformat()[:10])))
        return True
    return False


def handle_enterprise_message(bot, message):
    chat = message.get("chat") or {}
    actor = message.get("from") or message.get("from_user") or {}
    text = str(message.get("text") or "").strip()
    if not text or actor.get("id") is None or chat.get("id") is None:
        return False
    # Persian aliases are normalized by the main dispatcher before this handler.
    aliases = (
        ("/enterprise", "مرکز سازمانی"), ("/customers", "گزارش مشتریان"),
        ("/resellers", "پنل نمایندگان"),
        ("/reseller_requests", "درخواست‌های نمایندگان"),
        ("/reseller_approve ", "تأیید تمدید "),
        ("/reseller_reject ", "رد درخواست نماینده "),
        ("/reseller_request ", "درخواست تمدید گروه "), ("/reseller_add ", "افزودن نماینده "),
        ("/reseller_remove ", "حذف نماینده "), ("/enterprise_dashboard", "داشبورد سازمانی گروه"),
        ("/enterprise_growth", "گزارش رشد گروه"), ("/feature_usage", "آمار قابلیت‌ها"),
        ("/faq_add ", "ثبت پرسش "), ("/faq ", "پرسش "), ("/rule_add ", "ثبت قانون "),
        ("/rules_clear", "حذف قوانین خودکار"), ("/schedule ", "زمان‌بندی پیام "),
        ("/schedules", "فهرست پیام‌های زمان‌بندی‌شده"), ("/case_add ", "ثبت پرونده "),
        ("/cases", "پرونده‌های گروه"), ("/group_brand ", "تنظیم برند گروه "),
        ("/feature_on ", "فعال‌سازی قابلیت "), ("/feature_off ", "غیرفعال‌سازی قابلیت "),
        ("/settings_history", "تاریخچه تنظیمات"), ("/settings_restore ", "بازگشت تنظیمات نسخه "),
        ("/group_notifications", "مرکز اعلان‌های گروه"),
        ("/enterprise_dashboard", "داشبورد سازمانی گروه"),
        ("/enterprise_growth", "گزارش رشد گروه"),
        ("/faq_add ", "ثبت پرسش "),
        ("/faq ", "پرسش "),
        ("/rule_add ", "ثبت قانون "),
        ("/rules_clear", "حذف قوانین خودکار"),
        ("/schedule ", "زمان‌بندی پیام "),
        ("/schedules", "فهرست پیام‌های زمان‌بندی‌شده"),
        ("/case_add ", "ثبت پرونده "),
        ("/cases", "پرونده‌های گروه"),
        ("/group_brand ", "تنظیم برند گروه "),
        ("/feature_on ", "فعال‌سازی قابلیت "),
        ("/feature_off ", "غیرفعال‌سازی قابلیت "),
        ("/settings_history", "تاریخچه تنظیمات"),
        ("/settings_restore ", "بازگشت تنظیمات نسخه "),
        ("/group_notifications", "مرکز اعلان‌های گروه"),
        ("/enterprise", "مرکز سازمانی"),
        ("/customers", "گزارش مشتریان"),
        ("/resellers", "پنل نمایندگان"),
        ("/reseller_requests", "درخواست‌های نمایندگان"),
        ("/reseller_approve ", "تأیید تمدید "),
        ("/reseller_reject ", "رد درخواست نماینده "),
        ("/reseller_request ", "درخواست تمدید گروه "),
        ("/reseller_add ", "افزودن نماینده "),
        ("/reseller_remove ", "حذف نماینده "),
        ("/license_group ", "لایسنس گروه "),
    )
    for source, target in aliases:
        if text == source.strip() or (source.endswith(" ") and text.startswith(source)):
            text = target + (text[len(source):] if source.endswith(" ") else "")
            break
    _ensure()
    if chat.get("type") == "private":
        if _owner(actor):
            return _owner_commands(bot, chat["id"], actor, text)
        if text.startswith("درخواست تمدید گروه "):
            match = re.fullmatch(r"درخواست تمدید گروه (-?\d+) (\d{1,4})", text)
            if not match:
                _send(bot, chat["id"], "فرمت: درخواست تمدید گروه شناسه‌گروه تعدادروز")
                return True
            group_id, days = match.group(1), int(match.group(2))
            if not 1 <= days <= 3650:
                _send(bot, chat["id"], "مدت باید بین ۱ تا ۳۶۵۰ روز باشد.")
                return True
            with connect() as db:
                reseller = db.execute("SELECT 1 FROM mg_enterprise_resellers WHERE user_id=?", (str(actor["id"]),)).fetchone()
                group = db.execute("SELECT 1 FROM groups WHERE chat_id=?", (group_id,)).fetchone()
                if not reseller:
                    _send(bot, chat["id"], "دسترسی نمایندگی برای این حساب فعال نیست.")
                    return True
                if not group:
                    _send(bot, chat["id"], "گروه هنوز در سامانه ثبت نشده است.")
                    return True
                cur = db.execute("INSERT INTO mg_reseller_requests(reseller_id,chat_id,days,created_at) VALUES(?,?,?,?)", (str(actor["id"]), group_id, days, _now()))
            _send(bot, chat["id"], "✅ درخواست تمدید #{} برای بررسی مالک ثبت شد؛ فعال‌سازی پس از تأیید انجام می‌شود.".format(cur.lastrowid))
            return True
        return False

    if chat.get("type") not in GROUP_TYPES:
        return False
    chat_id, uid = chat["id"], actor["id"]
    # Existing group admins can operate group-level business tools.
    command_prefixes = (
        "داشبورد سازمانی گروه", "گزارش رشد گروه", "آمار قابلیت‌ها",
        "ثبت پرسش ", "پرسش ", "ثبت قانون ", "حذف قوانین خودکار",
        "زمان‌بندی پیام ", "فهرست پیام‌های زمان‌بندی‌شده",
        "ثبت پرونده ", "پرونده‌های گروه", "تنظیم برند گروه ",
        "فعال‌سازی قابلیت ", "غیرفعال‌سازی قابلیت ",
        "تاریخچه تنظیمات", "بازگشت تنظیمات نسخه ",
        "مرکز اعلان‌های گروه",
    )
    is_auto_faq = text.startswith("پرسش ")
    if not any(text == p or text.startswith(p) for p in command_prefixes) and not is_auto_faq:
        # Count only actual, recognized feature activity, never raw message contents.
        return _run_auto_rule(bot, chat_id, text)
    if not _admin(bot, chat_id, uid) and not is_auto_faq:
        _send(bot, chat_id, "⛔ این ابزار فقط برای مدیر تأییدشده همین گروه فعال است.")
        return True

    feature_key = _feature_key(text)
    if feature_key:
        cfg = get_group_settings(chat_id)
        flags = cfg.get("enterprise_feature_flags", {}) if isinstance(cfg, dict) else {}
        if isinstance(flags, dict) and flags.get(feature_key) is False:
            _send(bot, chat_id, "⛔ قابلیت «{}» در تنظیمات این گروه غیرفعال است.".format(feature_key))
            return True

    if is_auto_faq and not _admin(bot, chat_id, uid):
        query = text[len("پرسش "):].strip().casefold()
        with connect() as db:
            rows = db.execute("SELECT question,answer FROM mg_group_faq WHERE chat_id=? ORDER BY id DESC LIMIT 100", (str(chat_id),)).fetchall()
        match = next((r for r in rows if query and (query in r["question"].casefold() or r["question"].casefold() in query)), None)
        _send(bot, chat_id, html.escape(match["answer"]) if match else "پاسخی در پایگاه پرسش‌های این گروه پیدا نشد.")
        return True

    with connect() as db:
        db.execute(
            "INSERT INTO mg_group_feature_usage(chat_id,feature,usage_count,updated_at) VALUES(?,?,1,?) "
            "ON CONFLICT(chat_id,feature) DO UPDATE SET usage_count=usage_count+1,updated_at=excluded.updated_at",
            (str(chat_id), text.split(" ", 1)[0], _now()),
        )

    if text in ("داشبورد سازمانی گروه", "گزارش رشد گروه", "آمار قابلیت‌ها"):
        _send(bot, chat_id, _group_dashboard(chat_id, chat.get("title")))
        log_action(uid, "enterprise_group_dashboard", "chat_id={}".format(chat_id))
        return True
    if text.startswith("ثبت پرسش "):
        raw = text[len("ثبت پرسش "):]
        if "|" not in raw:
            _send(bot, chat_id, "فرمت: <code>ثبت پرسش سؤال | پاسخ</code>")
            return True
        q, a = [x.strip() for x in raw.split("|", 1)]
        if not q or not a or len(q) > 250 or len(a) > MAX_TEXT:
            _send(bot, chat_id, "سؤال یا پاسخ خالی/بیش از حد طولانی است.")
            return True
        with connect() as db:
            db.execute("INSERT INTO mg_group_faq(chat_id,question,answer,created_by,created_at) VALUES(?,?,?,?,?)", (str(chat_id), q, a, str(uid), _now()))
        _send(bot, chat_id, "✅ پرسش متداول ثبت شد.")
        return True
    if text.startswith("پرسش "):
        query = text[len("پرسش "):].strip().casefold()
        with connect() as db:
            rows = db.execute("SELECT question,answer FROM mg_group_faq WHERE chat_id=? ORDER BY id DESC LIMIT 100", (str(chat_id),)).fetchall()
        match = next((r for r in rows if query and (query in r["question"].casefold() or r["question"].casefold() in query)), None)
        _send(bot, chat_id, html.escape(match["answer"]) if match else "پاسخی در پایگاه پرسش‌های این گروه پیدا نشد.")
        return True
    if text.startswith("ثبت قانون "):
        raw = text[len("ثبت قانون "):]
        if "|" not in raw:
            _send(bot, chat_id, "فرمت: <code>ثبت قانون عبارت | پاسخ</code>")
            return True
        trigger, response = [x.strip() for x in raw.split("|", 1)]
        if not trigger or len(trigger) > 100 or not response or len(response) > 800:
            _send(bot, chat_id, "عبارت یا پاسخ نامعتبر است.")
            return True
        with connect() as db:
            count = db.execute("SELECT COUNT(*) n FROM mg_group_rules WHERE chat_id=? AND enabled=1", (str(chat_id),)).fetchone()["n"]
            if count >= 20:
                _send(bot, chat_id, "حداکثر ۲۰ قانون فعال برای هر گروه مجاز است.")
                return True
            db.execute("INSERT INTO mg_group_rules(chat_id,trigger_text,response_text,created_by,created_at) VALUES(?,?,?,?,?)", (str(chat_id), trigger.casefold(), response, str(uid), _now()))
        _send(bot, chat_id, "✅ قانون پاسخ خودکار ثبت شد.")
        return True
    if text == "حذف قوانین خودکار":
        with connect() as db:
            db.execute("UPDATE mg_group_rules SET enabled=0 WHERE chat_id=?", (str(chat_id),))
        _send(bot, chat_id, "✅ قوانین پاسخ خودکار این گروه غیرفعال شدند.")
        return True
    if text.startswith("زمان‌بندی پیام "):
        raw = text[len("زمان‌بندی پیام "):]
        if "|" not in raw:
            _send(bot, chat_id, "فرمت: <code>زمان‌بندی پیام 2026-12-31 18:30 | متن پیام</code> (زمان بر اساس UTC)")
            return True
        when, body = [x.strip() for x in raw.split("|", 1)]
        try:
            due = datetime.strptime(when, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        except ValueError:
            _send(bot, chat_id, "تاریخ باید با قالب YYYY-MM-DD HH:MM باشد.")
            return True
        if due <= datetime.now(timezone.utc) or not body or len(body) > MAX_TEXT:
            _send(bot, chat_id, "زمان باید در آینده باشد و متن حداکثر ۲۵۰۰ نویسه باشد.")
            return True
        with connect() as db:
            db.execute("INSERT INTO mg_group_schedules(chat_id,creator_id,body,due_at,created_at) VALUES(?,?,?,?,?)", (str(chat_id), str(uid), body, due.isoformat(), _now()))
        _notify(chat_id, "پیام جدید برای زمان‌بندی ثبت شد.")
        _send(bot, chat_id, "✅ پیام زمان‌بندی شد. زمان بر اساس UTC است؛ ارسال در اولین نوبت اجرای زمان‌بند پس از موعد انجام می‌شود.")
        return True
    if text == "فهرست پیام‌های زمان‌بندی‌شده":
        with connect() as db:
            rows = db.execute("SELECT id,due_at,status FROM mg_group_schedules WHERE chat_id=? ORDER BY id DESC LIMIT 15", (str(chat_id),)).fetchall()
        _send(bot, chat_id, "🗓 <b>پیام‌های زمان‌بندی‌شده</b>\n" + ("\n".join("• #{} | {} | {}".format(r["id"], html.escape(r["due_at"][:16]), html.escape(r["status"])) for r in rows) or "موردی ثبت نشده است."))
        return True
    if text.startswith("ثبت پرونده "):
        body = text[len("ثبت پرونده "):].strip()
        if not body or len(body) > MAX_TEXT:
            _send(bot, chat_id, "متن پرونده معتبر نیست.")
            return True
        with connect() as db:
            cur = db.execute("INSERT INTO mg_group_cases(chat_id,actor_id,body,created_at) VALUES(?,?,?,?)", (str(chat_id), str(uid), body, _now()))
            case_id = cur.lastrowid
        _notify(chat_id, "پرونده مدیریتی جدید ثبت شد.")
        _send(bot, chat_id, "📁 پرونده مدیریتی #{} ثبت شد.".format(case_id))
        return True
    if text == "پرونده‌های گروه":
        with connect() as db:
            rows = db.execute("SELECT id,actor_id,body,status,created_at FROM mg_group_cases WHERE chat_id=? ORDER BY id DESC LIMIT 15", (str(chat_id),)).fetchall()
        _send(bot, chat_id, "📁 <b>پرونده‌های اخیر گروه</b>\n" + ("\n".join("#{} | مدیر {} | {} | {}".format(r["id"], html.escape(r["actor_id"]), html.escape(r["body"][:120]), r["status"]) for r in rows) or "پرونده‌ای ثبت نشده است."))
        return True
    if text.startswith("تنظیم برند گروه "):
        brand = text[len("تنظیم برند گروه "):].strip()
        if not brand or len(brand) > 80:
            _send(bot, chat_id, "نام برند باید بین ۱ تا ۸۰ نویسه باشد.")
            return True
        cfg = get_group_settings(chat_id)
        if not isinstance(cfg, dict):
            cfg = {}
        _save_version(chat_id, uid)
        cfg["custom_group_brand"] = brand
        set_group_settings(chat_id, cfg)
        _send(bot, chat_id, "✅ نام نمایشی برند این گروه ذخیره شد.")
        return True
    if text.startswith("فعال‌سازی قابلیت ") or text.startswith("غیرفعال‌سازی قابلیت "):
        enable = text.startswith("فعال‌سازی")
        feature = text.split("قابلیت ", 1)[1].strip()
        if not re.fullmatch(r"[a-zA-Z0-9_\u0600-\u06FF -]{1,60}", feature):
            _send(bot, chat_id, "نام قابلیت نامعتبر است.")
            return True
        cfg = get_group_settings(chat_id)
        if not isinstance(cfg, dict):
            cfg = {}
        _save_version(chat_id, uid)
        flags = cfg.get("enterprise_feature_flags")
        if not isinstance(flags, dict):
            flags = {}
        flags[feature] = enable
        cfg["enterprise_feature_flags"] = flags
        set_group_settings(chat_id, cfg)
        _send(bot, chat_id, "✅ وضعیت قابلیت «{}» ذخیره شد.".format(html.escape(feature)))
        return True
    if text == "تاریخچه تنظیمات":
        with connect() as db:
            rows = db.execute("SELECT id,actor_id,created_at FROM mg_group_setting_versions WHERE chat_id=? ORDER BY id DESC LIMIT 10", (str(chat_id),)).fetchall()
        _send(bot, chat_id, "🧾 <b>نسخه‌های تنظیمات</b>\n" + ("\n".join("#{} | مدیر {} | {}".format(r["id"], r["actor_id"], r["created_at"][:16]) for r in rows) or "نسخه‌ای ثبت نشده است."))
        return True
    if text.startswith("بازگشت تنظیمات نسخه "):
        raw = text.rsplit(" ", 1)[-1]
        if not raw.isdigit():
            _send(bot, chat_id, "شناسه نسخه باید عدد باشد.")
            return True
        with connect() as db:
            row = db.execute("SELECT settings_json FROM mg_group_setting_versions WHERE id=? AND chat_id=?", (int(raw), str(chat_id))).fetchone()
        if not row:
            _send(bot, chat_id, "نسخه‌ای با این شناسه برای همین گروه پیدا نشد.")
            return True
        try:
            snapshot = json.loads(row["settings_json"])
            if not isinstance(snapshot, dict):
                raise ValueError("invalid settings")
            _save_version(chat_id, uid)
            set_group_settings(chat_id, snapshot)
        except Exception:
            _send(bot, chat_id, "بازیابی نسخه انجام نشد.")
            return True
        _send(bot, chat_id, "✅ تنظیمات نسخه #{} بازیابی شد.".format(raw))
        return True
    if text == "مرکز اعلان‌های گروه":
        with connect() as db:
            rows = db.execute("SELECT id,body,created_at FROM mg_group_notifications WHERE chat_id=? AND seen=0 ORDER BY id DESC LIMIT 10", (str(chat_id),)).fetchall()
            db.execute("UPDATE mg_group_notifications SET seen=1 WHERE chat_id=?", (str(chat_id),))
        _send(bot, chat_id, "🔔 <b>اعلان‌های گروه</b>\n" + ("\n".join("• " + html.escape(r["body"]) for r in rows) or "اعلان خوانده‌نشده‌ای وجود ندارد."))
        return True
    return False


def _run_auto_rule(bot, chat_id, text):
    if not text or text.startswith("/") or len(text) > 1000:
        return False
    try:
        with connect() as db:
            rows = db.execute("SELECT trigger_text,response_text FROM mg_group_rules WHERE chat_id=? AND enabled=1 ORDER BY id DESC LIMIT 20", (str(chat_id),)).fetchall()
        lowered = text.casefold()
        for row in rows:
            trigger = str(row["trigger_text"] or "")
            if trigger and trigger in lowered:
                _send(bot, chat_id, html.escape(str(row["response_text"])))
                return True
    except Exception:
        log.exception("Auto rule lookup failed")
    return False
