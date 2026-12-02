"""SQLite persistence for accounts, trial periods, group config and audit trail."""
import sqlite3
from datetime import datetime, timedelta, timezone
from config import DB_PATH
def connect():
    db = sqlite3.connect(DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA foreign_keys=ON')
    return db
def init_db():
    with connect() as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS users(user_id TEXT PRIMARY KEY, username TEXT NOT NULL DEFAULT '', first_name TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, trial_started_at TEXT, trial_ends_at TEXT, access_until TEXT, trial_used INTEGER NOT NULL DEFAULT 0, blocked INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS groups(chat_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', owner_id TEXT NOT NULL DEFAULT '', settings_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS audit_logs(id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS idx_logs_created ON audit_logs(created_at);''')
def upsert_user(uid, username='', first_name=''):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as db:
        db.execute('INSERT INTO users(user_id,username,first_name,created_at) VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,first_name=excluded.first_name', (str(uid), username or '', first_name or '', now))
def start_trial_once(uid):
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=30)
    with connect() as db:
        row = db.execute('SELECT trial_used,access_until FROM users WHERE user_id=?', (str(uid),)).fetchone()
        if not row: return False, None
        if row['access_until']:
            try:
                existing = datetime.fromisoformat(row['access_until'])
                if existing > now: return True, existing
            except ValueError: pass
        if row['trial_used']: return False, None
        db.execute('UPDATE users SET trial_used=1,trial_started_at=?,trial_ends_at=? WHERE user_id=?', (now.isoformat(), end.isoformat(), str(uid)))
        return True, end
def grant_access(uid, days):
    now = datetime.now(timezone.utc)
    with connect() as db:
        row = db.execute('SELECT access_until FROM users WHERE user_id=?', (str(uid),)).fetchone()
        base = now
        if row and row['access_until']:
            try:
                existing = datetime.fromisoformat(row['access_until'])
                if existing > now: base = existing
            except ValueError: pass
        until = base + timedelta(days=max(1, int(days)))
        db.execute('UPDATE users SET access_until=? WHERE user_id=?', (until.isoformat(), str(uid)))
        return until
def access_status(uid):
    now = datetime.now(timezone.utc)
    with connect() as db:
        row = db.execute('SELECT * FROM users WHERE user_id=?', (str(uid),)).fetchone()
    if not row or row['blocked']: return False, None
    value = row['access_until'] or row['trial_ends_at']
    if not value: return False, None
    try: end = datetime.fromisoformat(value)
    except ValueError: return False, None
    return end > now, end
def log_action(actor, action, detail=''):
    with connect() as db:
        db.execute('INSERT INTO audit_logs(actor_id,action,detail,created_at) VALUES(?,?,?,?)', (str(actor), action, str(detail)[:1000], datetime.now(timezone.utc).isoformat()))
