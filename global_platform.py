"""Additive persistence primitives for MASIH GUARD GLOBAL platform modules.

Namespaced tables only. No legacy tables, callbacks or moderation rules are modified.
"""
from __future__ import annotations
import json
from datetime import datetime, timezone
from database import connect

def now_iso():
    return datetime.now(timezone.utc).isoformat()

def init_platform_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mgp_tickets(
          id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, scope_id TEXT NOT NULL,
          subject TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mgp_ticket_messages(
          id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL,
          actor_id TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mgp_audit(
          id INTEGER PRIMARY KEY AUTOINCREMENT, scope_id TEXT NOT NULL, actor_id TEXT NOT NULL,
          action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mgp_automations(
          id INTEGER PRIMARY KEY AUTOINCREMENT, scope_id TEXT NOT NULL, name TEXT NOT NULL,
          trigger_name TEXT NOT NULL, action_json TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mgp_forms(
          id INTEGER PRIMARY KEY AUTOINCREMENT, scope_id TEXT NOT NULL, title TEXT NOT NULL,
          schema_json TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mgp_form_answers(
          id INTEGER PRIMARY KEY AUTOINCREMENT, form_id INTEGER NOT NULL, user_id TEXT NOT NULL,
          answer_json TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mgp_scheduled(
          id INTEGER PRIMARY KEY AUTOINCREMENT, scope_id TEXT NOT NULL, creator_id TEXT NOT NULL,
          body TEXT NOT NULL, run_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
          created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mgp_knowledge(
          id INTEGER PRIMARY KEY AUTOINCREMENT, scope_id TEXT NOT NULL, question TEXT NOT NULL,
          answer TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mgp_config_versions(
          id INTEGER PRIMARY KEY AUTOINCREMENT, scope_id TEXT NOT NULL, actor_id TEXT NOT NULL,
          config_json TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mgp_plugins(
          plugin_key TEXT PRIMARY KEY, title TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
          config_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mgp_customers(
          customer_id TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'active',
          tier TEXT NOT NULL DEFAULT 'free', notes TEXT NOT NULL DEFAULT '',
          updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mgp_lab_runs(
          id INTEGER PRIMARY KEY AUTOINCREMENT, scope_id TEXT NOT NULL, feature_key TEXT NOT NULL,
          result_json TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS mgp_ticket_scope_idx ON mgp_tickets(scope_id,status);
        CREATE INDEX IF NOT EXISTS mgp_schedule_due_idx ON mgp_scheduled(status,run_at);
        CREATE INDEX IF NOT EXISTS mgp_knowledge_scope_idx ON mgp_knowledge(scope_id);
        """)

def audit(scope_id, actor_id, action, detail=""):
    with connect() as db:
        db.execute("INSERT INTO mgp_audit(scope_id,actor_id,action,detail,created_at) VALUES(?,?,?,?,?)",
                   (str(scope_id),str(actor_id),str(action)[:100],str(detail)[:2000],now_iso()))

def create_ticket(user_id, scope_id, subject, body):
    subject=str(subject).strip()[:160]; body=str(body).strip()[:4000]
    if not subject or not body: raise ValueError("subject and body are required")
    stamp=now_iso()
    with connect() as db:
        cur=db.execute("INSERT INTO mgp_tickets(user_id,scope_id,subject,created_at,updated_at) VALUES(?,?,?,?,?)",
                       (str(user_id),str(scope_id),subject,stamp,stamp))
        ticket_id=cur.lastrowid
        db.execute("INSERT INTO mgp_ticket_messages(ticket_id,actor_id,body,created_at) VALUES(?,?,?,?)",
                   (ticket_id,str(user_id),body,stamp))
    audit(scope_id,user_id,"ticket.created",str(ticket_id))
    return ticket_id

def ticket_reply(ticket_id, actor_id, body, status=None):
    body=str(body).strip()[:4000]
    if not body: raise ValueError("empty reply")
    with connect() as db:
        row=db.execute("SELECT scope_id FROM mgp_tickets WHERE id=?",(int(ticket_id),)).fetchone()
        if not row: raise ValueError("ticket not found")
        stamp=now_iso()
        db.execute("INSERT INTO mgp_ticket_messages(ticket_id,actor_id,body,created_at) VALUES(?,?,?,?)",
                   (int(ticket_id),str(actor_id),body,stamp))
        db.execute("UPDATE mgp_tickets SET status=?,updated_at=? WHERE id=?",
                   (status or "open",stamp,int(ticket_id)))
    audit(row["scope_id"],actor_id,"ticket.reply",str(ticket_id))

def save_knowledge(scope_id, question, answer):
    q=str(question).strip()[:300]; a=str(answer).strip()[:3000]
    if not q or not a: raise ValueError("question and answer required")
    with connect() as db:
        cur=db.execute("INSERT INTO mgp_knowledge(scope_id,question,answer,created_at) VALUES(?,?,?,?)",
                       (str(scope_id),q,a,now_iso()))
        return cur.lastrowid

def search_knowledge(scope_id, term, limit=5):
    needle="%"+str(term).strip()[:100]+"%"
    with connect() as db:
        rows=db.execute("SELECT id,question,answer FROM mgp_knowledge WHERE scope_id=? AND (question LIKE ? OR answer LIKE ?) ORDER BY id DESC LIMIT ?",
                        (str(scope_id),needle,needle,max(1,min(int(limit),20)))).fetchall()
    return [dict(r) for r in rows]

def save_config_version(scope_id, actor_id, config):
    payload=json.dumps(config,ensure_ascii=False,sort_keys=True)
    if len(payload)>50000: raise ValueError("configuration too large")
    with connect() as db:
        cur=db.execute("INSERT INTO mgp_config_versions(scope_id,actor_id,config_json,created_at) VALUES(?,?,?,?)",
                       (str(scope_id),str(actor_id),payload,now_iso()))
        return cur.lastrowid

def list_due_messages(limit=20):
    with connect() as db:
        rows=db.execute("SELECT * FROM mgp_scheduled WHERE status='pending' AND run_at<=? ORDER BY run_at LIMIT ?",
                        (now_iso(),max(1,min(int(limit),100)))).fetchall()
    return [dict(r) for r in rows]

def mark_scheduled_sent(message_id):
    with connect() as db:
        cur=db.execute("UPDATE mgp_scheduled SET status='sent' WHERE id=? AND status='pending'",(int(message_id),))
        return cur.rowcount==1

def create_form(scope_id,title,schema):
    payload=json.dumps(schema,ensure_ascii=False)
    if len(payload)>12000: raise ValueError("form schema too large")
    with connect() as db:
        cur=db.execute("INSERT INTO mgp_forms(scope_id,title,schema_json,created_at) VALUES(?,?,?,?)",
                       (str(scope_id),str(title)[:160],payload,now_iso()))
        return cur.lastrowid

def submit_form(form_id,user_id,answers):
    payload=json.dumps(answers,ensure_ascii=False)
    if len(payload)>12000: raise ValueError("answers too large")
    with connect() as db:
        row=db.execute("SELECT enabled FROM mgp_forms WHERE id=?",(int(form_id),)).fetchone()
        if not row or not row["enabled"]: raise ValueError("form unavailable")
        db.execute("INSERT INTO mgp_form_answers(form_id,user_id,answer_json,created_at) VALUES(?,?,?,?)",
                   (int(form_id),str(user_id),payload,now_iso()))

def customer_set(customer_id,status="active",tier="free",notes=""):
    if status not in {"active","suspended"}: raise ValueError("invalid status")
    with connect() as db:
        db.execute("INSERT INTO mgp_customers(customer_id,status,tier,notes,updated_at) VALUES(?,?,?,?,?) "
                   "ON CONFLICT(customer_id) DO UPDATE SET status=excluded.status,tier=excluded.tier,notes=excluded.notes,updated_at=excluded.updated_at",
                   (str(customer_id),status,str(tier)[:40],str(notes)[:1000],now_iso()))

def platform_snapshot():
    tables=("mgp_tickets","mgp_audit","mgp_automations","mgp_forms","mgp_scheduled",
            "mgp_knowledge","mgp_config_versions","mgp_plugins","mgp_customers","mgp_lab_runs")
    with connect() as db:
        result={}
        for table in tables:
            result[table]=int(db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0])
        result["pending_scheduled"]=int(db.execute("SELECT COUNT(*) FROM mgp_scheduled WHERE status='pending'").fetchone()[0])
    return result
