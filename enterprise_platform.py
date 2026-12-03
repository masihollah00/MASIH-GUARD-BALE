"""Enterprise control-plane primitives for MASIH GUARD BALE.

All tables are additive and namespaced. This module deliberately does not
rewrite legacy moderation, trial, billing, games, or panel state.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from database import connect


ROLES = {
    "owner": {"*"},
    "admin": {"tenant:read", "tenant:write", "policy:read", "policy:write",
              "incidents:read", "incidents:write", "events:read", "queue:read",
              "queue:write", "usage:read", "approvals:read", "approvals:decide",
              "release:read", "release:write"},
    "operator": {"tenant:read", "policy:read", "incidents:read", "incidents:write",
                 "events:read", "queue:read", "queue:write", "usage:read",
                 "approvals:read", "release:read"},
    "viewer": {"tenant:read", "policy:read", "incidents:read", "events:read",
               "queue:read", "usage:read", "approvals:read", "release:read"},
}

# The 50 requested capabilities are registered as a governed delivery catalogue.
# Registration is not a claim that every external integration is already live.
FEATURE_CATALOG = [
    ("command_dashboard", "مرکز فرماندهی زنده", "command"),
    ("group_relationship_map", "نقشه ارتباط گروه‌ها", "command"),
    ("global_commands", "فرمان‌های سراسری", "command"),
    ("group_operations", "عملیات گروه‌ها از یک پنل", "command"),
    ("customer_dashboard", "داشبورد مشتری", "command"),
    ("critical_alerts", "اعلان رویداد بحرانی", "command"),
    ("group_comparison", "مقایسه عملکرد گروه‌ها", "command"),
    ("service_status", "وضعیت سرویس‌ها", "command"),
    ("customer_dossier", "پرونده مشتری", "customers"),
    ("service_history", "تاریخچه خدمات", "customers"),
    ("service_quality", "کیفیت خدمات", "customers"),
    ("customer_segments", "دسته‌بندی مشتریان", "customers"),
    ("sales_representatives", "نمایندگان فروش", "customers"),
    ("plan_upgrade", "ارتقای پلن", "customers"),
    ("plan_limits", "محدودیت‌های پلن", "customers"),
    ("renewal_center", "تمدید اشتراک", "customers"),
    ("activity_trends", "روند فعالیت اعضا", "intelligence"),
    ("peak_hours", "ساعات فعالیت گروه", "intelligence"),
    ("behavior_changes", "تغییر رفتار گروه", "intelligence"),
    ("settings_recommendations", "پیشنهاد تنظیمات", "intelligence"),
    ("group_events", "رویدادهای گروه", "intelligence"),
    ("admin_performance", "عملکرد مدیران", "intelligence"),
    ("response_quality", "کیفیت پاسخ‌گویی", "intelligence"),
    ("rules_recommendations", "پیشنهاد قوانین", "intelligence"),
    ("multi_queue", "صف‌های پردازش مستقل", "infrastructure"),
    ("priority_queue", "اولویت عملیات", "infrastructure"),
    ("resource_quotas", "سهمیه منابع ماژول‌ها", "infrastructure"),
    ("job_lifecycle", "چرخه عمر وظایف", "infrastructure"),
    ("service_watchdog", "تشخیص توقف سرویس", "infrastructure"),
    ("module_dependencies", "وابستگی ماژول‌ها", "infrastructure"),
    ("database_capacity", "ظرفیت پایگاه داده", "infrastructure"),
    ("restart_recovery", "بازیابی پس از راه‌اندازی", "infrastructure"),
    ("customer_api", "API مشتریان", "integrations"),
    ("event_webhooks", "Webhook رویدادها", "integrations"),
    ("api_key_management", "مدیریت کلید API", "integrations"),
    ("developer_docs", "مستندات توسعه‌دهندگان", "integrations"),
    ("plugin_versions", "نسخه افزونه‌ها", "integrations"),
    ("plugin_compatibility", "سازگاری افزونه‌ها", "integrations"),
    ("plugin_sandbox", "محیط آزمایش افزونه", "integrations"),
    ("integration_diagnostics", "عیب‌یابی یکپارچه‌سازی", "integrations"),
    ("multi_org", "مدیریت چندسازمانی", "global_special"),
    ("policy_engine", "موتور سیاست هوشمند", "global_special"),
    ("custom_reports", "گزارش مدیریتی سفارشی", "global_special"),
    ("approval_workflows", "گردش‌کار تأیید", "global_special"),
    ("audit_center", "مرکز ممیزی", "global_special"),
    ("controlled_release", "انتشار کنترل‌شده", "global_special"),
    ("dependency_center", "مرکز وابستگی‌ها", "global_special"),
    ("conditional_rules", "موتور قوانین شرطی", "global_special"),
    ("resource_costs", "تحلیل هزینه منابع", "global_special"),
    ("crisis_center", "مرکز مدیریت بحران", "global_special"),
]


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def init_enterprise_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mge_tenants(
          tenant_id TEXT PRIMARY KEY, title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
          plan TEXT NOT NULL DEFAULT 'trial', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mge_members(
          tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, role TEXT NOT NULL,
          granted_by TEXT NOT NULL, created_at TEXT NOT NULL,
          PRIMARY KEY(tenant_id,user_id));
        CREATE TABLE IF NOT EXISTS mge_policies(
          tenant_id TEXT NOT NULL, policy_key TEXT NOT NULL, revision INTEGER NOT NULL,
          policy_json TEXT NOT NULL, actor_id TEXT NOT NULL, updated_at TEXT NOT NULL,
          PRIMARY KEY(tenant_id,policy_key));
        CREATE TABLE IF NOT EXISTS mge_approvals(
          id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL,
          requester_id TEXT NOT NULL, action_key TEXT NOT NULL, payload_json TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'pending', decided_by TEXT, decision_note TEXT NOT NULL DEFAULT '',
          created_at TEXT NOT NULL, decided_at TEXT);
        CREATE TABLE IF NOT EXISTS mge_incidents(
          id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL,
          severity TEXT NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
          status TEXT NOT NULL DEFAULT 'open', opened_by TEXT NOT NULL,
          assigned_to TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mge_events(
          id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL,
          actor_id TEXT NOT NULL, event_key TEXT NOT NULL, detail_json TEXT NOT NULL,
          created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mge_queue(
          id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL,
          queue_name TEXT NOT NULL, task_key TEXT NOT NULL, payload_json TEXT NOT NULL,
          priority INTEGER NOT NULL DEFAULT 50, status TEXT NOT NULL DEFAULT 'pending',
          idempotency_key TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
          available_at TEXT NOT NULL, claimed_by TEXT, created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL, UNIQUE(tenant_id,idempotency_key));
        CREATE TABLE IF NOT EXISTS mge_usage(
          id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL,
          metric_key TEXT NOT NULL, amount REAL NOT NULL, recorded_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mge_release_flags(
          tenant_id TEXT NOT NULL, feature_key TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
          rollout_percent INTEGER NOT NULL DEFAULT 0, updated_by TEXT NOT NULL, updated_at TEXT NOT NULL,
          PRIMARY KEY(tenant_id,feature_key));
        CREATE TABLE IF NOT EXISTS mge_audit(
          id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL,
          actor_id TEXT NOT NULL, action_key TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
          created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS mge_incident_idx ON mge_incidents(tenant_id,status,created_at);
        CREATE INDEX IF NOT EXISTS mge_event_idx ON mge_events(tenant_id,created_at);
        CREATE INDEX IF NOT EXISTS mge_queue_due_idx ON mge_queue(status,available_at,priority);
        CREATE INDEX IF NOT EXISTS mge_usage_idx ON mge_usage(tenant_id,metric_key,recorded_at);
        """)


def _audit(db, tenant_id, actor_id, action_key, detail=""):
    db.execute(
        "INSERT INTO mge_audit(tenant_id,actor_id,action_key,detail,created_at) VALUES(?,?,?,?,?)",
        (str(tenant_id), str(actor_id), str(action_key)[:100], str(detail)[:2000], now_iso()),
    )


def tenant_upsert(tenant_id, title, plan="trial", status="active"):
    if status not in {"active", "suspended", "maintenance"}:
        raise ValueError("invalid tenant status")
    stamp = now_iso()
    with connect() as db:
        db.execute("""INSERT INTO mge_tenants(tenant_id,title,status,plan,created_at,updated_at)
          VALUES(?,?,?,?,?,?) ON CONFLICT(tenant_id) DO UPDATE SET
          title=excluded.title,status=excluded.status,plan=excluded.plan,updated_at=excluded.updated_at""",
          (str(tenant_id), str(title).strip()[:160], status, str(plan)[:40], stamp, stamp))
        _audit(db, tenant_id, "system", "tenant.upsert", status)


def member_role_set(tenant_id, user_id, role, granted_by):
    if role not in ROLES:
        raise ValueError("invalid role")
    with connect() as db:
        exists = db.execute("SELECT 1 FROM mge_tenants WHERE tenant_id=?", (str(tenant_id),)).fetchone()
        if not exists:
            raise ValueError("tenant not found")
        db.execute("""INSERT INTO mge_members(tenant_id,user_id,role,granted_by,created_at)
          VALUES(?,?,?,?,?) ON CONFLICT(tenant_id,user_id) DO UPDATE SET
          role=excluded.role,granted_by=excluded.granted_by,created_at=excluded.created_at""",
          (str(tenant_id), str(user_id), role, str(granted_by), now_iso()))
        _audit(db, tenant_id, granted_by, "member.role.set", f"{user_id}:{role}")


def has_permission(tenant_id, user_id, permission):
    with connect() as db:
        row = db.execute("SELECT role FROM mge_members WHERE tenant_id=? AND user_id=?",
                         (str(tenant_id), str(user_id))).fetchone()
    if not row:
        return False
    permissions = ROLES.get(row["role"], set())
    return "*" in permissions or permission in permissions


def policy_set(tenant_id, policy_key, policy, actor_id):
    payload = json.dumps(policy, ensure_ascii=False, sort_keys=True)
    if len(payload) > 20000:
        raise ValueError("policy too large")
    with connect() as db:
        old = db.execute("SELECT revision FROM mge_policies WHERE tenant_id=? AND policy_key=?",
                         (str(tenant_id), str(policy_key))).fetchone()
        revision = (int(old["revision"]) + 1) if old else 1
        db.execute("""INSERT INTO mge_policies(tenant_id,policy_key,revision,policy_json,actor_id,updated_at)
          VALUES(?,?,?,?,?,?) ON CONFLICT(tenant_id,policy_key) DO UPDATE SET
          revision=excluded.revision,policy_json=excluded.policy_json,
          actor_id=excluded.actor_id,updated_at=excluded.updated_at""",
          (str(tenant_id), str(policy_key)[:100], revision, payload, str(actor_id), now_iso()))
        _audit(db, tenant_id, actor_id, "policy.updated", f"{policy_key}:r{revision}")
        return revision


def policy_get(tenant_id, policy_key):
    with connect() as db:
        row = db.execute("SELECT * FROM mge_policies WHERE tenant_id=? AND policy_key=?",
                         (str(tenant_id), str(policy_key))).fetchone()
    if not row:
        return None
    result = dict(row)
    result["policy"] = json.loads(result.pop("policy_json"))
    return result


def approval_request(tenant_id, requester_id, action_key, payload):
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    if len(encoded) > 20000:
        raise ValueError("approval payload too large")
    with connect() as db:
        cur = db.execute("""INSERT INTO mge_approvals
          (tenant_id,requester_id,action_key,payload_json,created_at)
          VALUES(?,?,?,?,?)""",
          (str(tenant_id), str(requester_id), str(action_key)[:100], encoded, now_iso()))
        approval_id = cur.lastrowid
        _audit(db, tenant_id, requester_id, "approval.requested", str(approval_id))
        return approval_id


def approval_decide(approval_id, actor_id, decision, note=""):
    if decision not in {"approved", "rejected"}:
        raise ValueError("invalid decision")
    with connect() as db:
        row = db.execute("SELECT tenant_id,requester_id,status FROM mge_approvals WHERE id=?",
                         (int(approval_id),)).fetchone()
        if not row:
            raise ValueError("approval not found")
        if row["status"] != "pending":
            raise ValueError("approval already decided")
        if str(row["requester_id"]) == str(actor_id):
            raise PermissionError("requester cannot approve their own request")
        if not has_permission(row["tenant_id"], actor_id, "approvals:decide"):
            raise PermissionError("approval permission required")
        stamp = now_iso()
        db.execute("""UPDATE mge_approvals SET status=?,decided_by=?,decision_note=?,decided_at=?
          WHERE id=? AND status='pending'""",
          (decision, str(actor_id), str(note)[:1000], stamp, int(approval_id)))
        _audit(db, row["tenant_id"], actor_id, "approval."+decision, str(approval_id))
        return True


def incident_open(tenant_id, severity, title, detail, actor_id):
    if severity not in {"info", "low", "medium", "high", "critical"}:
        raise ValueError("invalid severity")
    title = str(title).strip()
    if not title:
        raise ValueError("incident title required")
    stamp = now_iso()
    with connect() as db:
        cur = db.execute("""INSERT INTO mge_incidents
          (tenant_id,severity,title,detail,opened_by,created_at,updated_at)
          VALUES(?,?,?,?,?,?,?)""",
          (str(tenant_id), severity, title[:180], str(detail)[:4000], str(actor_id), stamp, stamp))
        _audit(db, tenant_id, actor_id, "incident.opened", f"{cur.lastrowid}:{severity}")
        return cur.lastrowid


def incident_update(incident_id, actor_id, status, assigned_to=None):
    if status not in {"open", "investigating", "mitigated", "resolved"}:
        raise ValueError("invalid incident status")
    with connect() as db:
        row = db.execute("SELECT tenant_id FROM mge_incidents WHERE id=?", (int(incident_id),)).fetchone()
        if not row:
            raise ValueError("incident not found")
        db.execute("""UPDATE mge_incidents SET status=?,assigned_to=?,updated_at=? WHERE id=?""",
                   (status, str(assigned_to) if assigned_to is not None else None, now_iso(), int(incident_id)))
        _audit(db, row["tenant_id"], actor_id, "incident.updated", f"{incident_id}:{status}")


def record_event(tenant_id, actor_id, event_key, detail=None):
    encoded = json.dumps(detail or {}, ensure_ascii=False, sort_keys=True)
    if len(encoded) > 12000:
        raise ValueError("event detail too large")
    with connect() as db:
        cur = db.execute("""INSERT INTO mge_events(tenant_id,actor_id,event_key,detail_json,created_at)
          VALUES(?,?,?,?,?)""",
          (str(tenant_id), str(actor_id), str(event_key)[:100], encoded, now_iso()))
        _audit(db, tenant_id, actor_id, "event.recorded", event_key)
        return cur.lastrowid


def queue_enqueue(tenant_id, queue_name, task_key, payload, idempotency_key, priority=50):
    if not str(idempotency_key).strip():
        raise ValueError("idempotency key required")
    if not 0 <= int(priority) <= 100:
        raise ValueError("priority must be 0..100")
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    if len(encoded) > 20000:
        raise ValueError("task payload too large")
    stamp = now_iso()
    with connect() as db:
        try:
            cur = db.execute("""INSERT INTO mge_queue
              (tenant_id,queue_name,task_key,payload_json,priority,idempotency_key,available_at,created_at,updated_at)
              VALUES(?,?,?,?,?,?,?,?,?)""",
              (str(tenant_id), str(queue_name)[:80], str(task_key)[:100], encoded,
               int(priority), str(idempotency_key)[:160], stamp, stamp, stamp))
            _audit(db, tenant_id, "system", "queue.enqueued", str(cur.lastrowid))
            return cur.lastrowid, True
        except Exception as exc:
            if "UNIQUE constraint failed" not in str(exc):
                raise
            row = db.execute("SELECT id FROM mge_queue WHERE tenant_id=? AND idempotency_key=?",
                             (str(tenant_id), str(idempotency_key)[:160])).fetchone()
            return int(row["id"]), False


def queue_claim(queue_name, worker_id):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT id,tenant_id FROM mge_queue
          WHERE status IN ('pending','retry') AND queue_name=? AND available_at<=?
          ORDER BY priority ASC,id ASC LIMIT 1""", (str(queue_name), now_iso())).fetchone()
        if not row:
            return None
        changed = db.execute("""UPDATE mge_queue SET status='running',claimed_by=?,
          attempts=attempts+1,updated_at=? WHERE id=? AND status IN ('pending','retry')""",
          (str(worker_id), now_iso(), int(row["id"]))).rowcount
        if changed != 1:
            return None
        _audit(db, row["tenant_id"], worker_id, "queue.claimed", str(row["id"]))
        return int(row["id"])


def queue_finish(task_id, worker_id, success=True, retry_delay_seconds=30):
    with connect() as db:
        row = db.execute("SELECT tenant_id,status,claimed_by FROM mge_queue WHERE id=?",
                         (int(task_id),)).fetchone()
        if not row or row["status"] != "running" or str(row["claimed_by"]) != str(worker_id):
            raise PermissionError("task is not owned by this worker")
        status = "done" if success else "retry"
        available = datetime.now(timezone.utc).timestamp() + max(1, min(int(retry_delay_seconds), 3600))
        retry_at = datetime.fromtimestamp(available, timezone.utc).isoformat()
        db.execute("UPDATE mge_queue SET status=?,available_at=?,updated_at=? WHERE id=?",
                   (status, retry_at, now_iso(), int(task_id)))
        _audit(db, row["tenant_id"], worker_id, "queue."+status, str(task_id))


def usage_record(tenant_id, metric_key, amount):
    amount = float(amount)
    if amount < 0:
        raise ValueError("usage amount cannot be negative")
    with connect() as db:
        db.execute("INSERT INTO mge_usage(tenant_id,metric_key,amount,recorded_at) VALUES(?,?,?,?)",
                   (str(tenant_id), str(metric_key)[:80], amount, now_iso()))


def usage_snapshot(tenant_id):
    with connect() as db:
        rows = db.execute("""SELECT metric_key,SUM(amount) AS total,COUNT(*) AS samples
          FROM mge_usage WHERE tenant_id=? GROUP BY metric_key ORDER BY metric_key""",
          (str(tenant_id),)).fetchall()
    return {r["metric_key"]: {"total": float(r["total"]), "samples": int(r["samples"])} for r in rows}


def release_flag_set(tenant_id, feature_key, enabled, rollout_percent, actor_id):
    percent = int(rollout_percent)
    if not 0 <= percent <= 100:
        raise ValueError("rollout percent must be 0..100")
    with connect() as db:
        db.execute("""INSERT INTO mge_release_flags
          (tenant_id,feature_key,enabled,rollout_percent,updated_by,updated_at)
          VALUES(?,?,?,?,?,?) ON CONFLICT(tenant_id,feature_key) DO UPDATE SET
          enabled=excluded.enabled,rollout_percent=excluded.rollout_percent,
          updated_by=excluded.updated_by,updated_at=excluded.updated_at""",
          (str(tenant_id), str(feature_key)[:100], int(bool(enabled)), percent, str(actor_id), now_iso()))
        _audit(db, tenant_id, actor_id, "release.flag.updated", feature_key)


def release_flag_get(tenant_id, feature_key):
    with connect() as db:
        row = db.execute("SELECT enabled,rollout_percent FROM mge_release_flags WHERE tenant_id=? AND feature_key=?",
                         (str(tenant_id), str(feature_key))).fetchone()
    return {"enabled": bool(row["enabled"]), "rollout_percent": int(row["rollout_percent"])} if row else {
        "enabled": False, "rollout_percent": 0
    }


def enterprise_snapshot(tenant_id=None):
    init_enterprise_db()
    result = {}
    with connect() as db:
        for key, table in (("tenants", "mge_tenants"), ("approvals", "mge_approvals"),
                           ("incidents_open", "mge_incidents"), ("events", "mge_events"),
                           ("queue_pending", "mge_queue"), ("audit", "mge_audit")):
            where = " WHERE tenant_id=?" if tenant_id is not None and key != "tenants" else ""
            params = (str(tenant_id),) if where else ()
            if key == "incidents_open":
                where += (" AND " if where else " WHERE ") + "status!='resolved'"
            if key == "approvals":
                where += (" AND " if where else " WHERE ") + "status='pending'"
            if key == "queue_pending":
                where += (" AND " if where else " WHERE ") + "status IN ('pending','retry','running')"
            result[key] = int(db.execute("SELECT COUNT(*) FROM "+table+where, params).fetchone()[0])
        if tenant_id is not None:
            result["tenant_id"] = str(tenant_id)
    return result


def list_incidents(tenant_id=None, limit=10):
    init_enterprise_db()
    with connect() as db:
        if tenant_id is None:
            rows = db.execute("SELECT * FROM mge_incidents ORDER BY id DESC LIMIT ?",
                              (max(1, min(int(limit), 50)),)).fetchall()
        else:
            rows = db.execute("SELECT * FROM mge_incidents WHERE tenant_id=? ORDER BY id DESC LIMIT ?",
                              (str(tenant_id), max(1, min(int(limit), 50)))).fetchall()
    return [dict(row) for row in rows]


def list_audit(tenant_id=None, limit=15):
    init_enterprise_db()
    with connect() as db:
        if tenant_id is None:
            rows = db.execute("SELECT * FROM mge_audit ORDER BY id DESC LIMIT ?",
                              (max(1, min(int(limit), 50)),)).fetchall()
        else:
            rows = db.execute("SELECT * FROM mge_audit WHERE tenant_id=? ORDER BY id DESC LIMIT ?",
                              (str(tenant_id), max(1, min(int(limit), 50)))).fetchall()
    return [dict(row) for row in rows]


def feature_catalog():
    return [{"key": key, "title": title, "area": area} for key, title, area in FEATURE_CATALOG]
