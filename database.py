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
        db.executescript('''
        CREATE TABLE IF NOT EXISTS users(
            user_id TEXT PRIMARY KEY, username TEXT NOT NULL DEFAULT '',
            first_name TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
            trial_started_at TEXT, trial_ends_at TEXT, access_until TEXT,
            trial_used INTEGER NOT NULL DEFAULT 0, blocked INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS groups(
            chat_id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
            owner_id TEXT NOT NULL DEFAULT '', settings_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL, trial_started_at TEXT, trial_ends_at TEXT,
            access_until TEXT
        );
        CREATE TABLE IF NOT EXISTS audit_logs(
            id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id TEXT NOT NULL,
            action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS bot_admins(
            user_id TEXT PRIMARY KEY, added_by TEXT NOT NULL,
            added_at TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'admin'
        );
        CREATE INDEX IF NOT EXISTS idx_logs_created ON audit_logs(created_at);
        ''')
        cols = {row[1] for row in db.execute("PRAGMA table_info(groups)").fetchall()}
        if "vip_renewals" not in cols:
            db.execute("ALTER TABLE groups ADD COLUMN vip_renewals INTEGER NOT NULL DEFAULT 0")
        for name in ("trial_started_at", "trial_ends_at", "access_until"):
            if name not in cols:
                db.execute(f"ALTER TABLE groups ADD COLUMN {name} TEXT")


def upsert_user(uid, username='', first_name=''):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as db:
        db.execute('INSERT INTO users(user_id,username,first_name,created_at) VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,first_name=excluded.first_name', (str(uid), username or '', first_name or '', now))
def start_trial_once(uid):
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=3)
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


def group_trial_status(chat_id, title="", owner_id=""):
    """Start one 3-day trial per group, independent of user accounts."""
    now = datetime.now(timezone.utc)
    with connect() as db:
        row = db.execute("SELECT * FROM groups WHERE chat_id=?", (str(chat_id),)).fetchone()
        if not row:
            end = now + timedelta(days=3)
            db.execute(
                "INSERT INTO groups(chat_id,title,owner_id,settings_json,created_at,trial_started_at,trial_ends_at) VALUES(?,?,?,?,?,?,?)",
                (str(chat_id), str(title or ""), str(owner_id or ""), "{}", now.isoformat(), now.isoformat(), end.isoformat()),
            )
            return True, end, True
        if title and title != row["title"]:
            db.execute("UPDATE groups SET title=? WHERE chat_id=?", (str(title), str(chat_id)))
        value = row["access_until"] or row["trial_ends_at"]
        if not value:
            end = now + timedelta(days=3)
            db.execute("UPDATE groups SET trial_started_at=?,trial_ends_at=? WHERE chat_id=?",
                       (now.isoformat(), end.isoformat(), str(chat_id)))
            return True, end, True
        try:
            end = datetime.fromisoformat(value)
        except ValueError:
            return False, None, False
        return end > now, end, False


def grant_group_access(chat_id, days=30):
    now = datetime.now(timezone.utc)
    with connect() as db:
        row = db.execute("SELECT access_until,trial_ends_at FROM groups WHERE chat_id=?", (str(chat_id),)).fetchone()
        if not row:
            raise ValueError("Group has not been registered")
        base = now
        for field in ("access_until", "trial_ends_at"):
            value = row[field]
            if value:
                try:
                    current = datetime.fromisoformat(value)
                    if current > base:
                        base = current
                except ValueError:
                    pass
        until = base + timedelta(days=max(1, int(days)))
        db.execute("UPDATE groups SET access_until=?,vip_renewals=vip_renewals+1 WHERE chat_id=?", (until.isoformat(), str(chat_id)))
        return until


def add_bot_admin(uid, added_by):
    now = datetime.now(timezone.utc).isoformat()
    with connect() as db:
        db.execute(
            "INSERT INTO bot_admins(user_id,added_by,added_at,role) VALUES(?,?,?,'admin') "
            "ON CONFLICT(user_id) DO UPDATE SET added_by=excluded.added_by, added_at=excluded.added_at",
            (str(uid), str(added_by), now),
        )


def remove_bot_admin(uid):
    with connect() as db:
        cur = db.execute("DELETE FROM bot_admins WHERE user_id=?", (str(uid),))
        return cur.rowcount > 0


def is_bot_admin(uid):
    with connect() as db:
        return db.execute("SELECT 1 FROM bot_admins WHERE user_id=?", (str(uid),)).fetchone() is not None


def list_bot_admins():
    with connect() as db:
        return db.execute("SELECT user_id,added_by,added_at,role FROM bot_admins ORDER BY added_at").fetchall()


def get_poll_offset():
    with connect() as db:
        row=db.execute("SELECT value FROM settings WHERE key='bale_poll_offset'").fetchone()
    if not row:return None
    try:return int(row["value"])
    except (TypeError,ValueError):return None


def set_poll_offset(offset):
    with connect() as db:
        db.execute("INSERT INTO settings(key,value) VALUES('bale_poll_offset',?) "
                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value",(str(int(offset)),))


def get_group_settings(chat_id):
    import json
    with connect() as db:
        row=db.execute("SELECT settings_json FROM groups WHERE chat_id=?",(str(chat_id),)).fetchone()
    if not row:return {}
    try:return json.loads(row["settings_json"] or "{}")
    except (TypeError,ValueError):return {}


def set_group_settings(chat_id, settings):
    import json
    now=datetime.now(timezone.utc).isoformat()
    with connect() as db:
        db.execute("INSERT INTO groups(chat_id,title,owner_id,settings_json,created_at) VALUES(?,?,?,?,?) "
                   "ON CONFLICT(chat_id) DO UPDATE SET settings_json=excluded.settings_json",
                   (str(chat_id),"","",json.dumps(settings,ensure_ascii=False),now))
