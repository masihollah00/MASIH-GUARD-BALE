"""Manual private-message subscription requests for MASIH GUARD."""
import sqlite3
from datetime import datetime, timedelta, timezone

PLANS = {
    1: {"days": 30, "amount_toman": 30000},
    2: {"days": 60, "amount_toman": 60000},
    3: {"days": 90, "amount_toman": 90000},
}


def _connect(path):
    db = sqlite3.connect(str(path), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=30000")
    return db


def init_owner_payments_db(path):
    with _connect(path) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS owner_payment_requests(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                group_id TEXT NOT NULL,
                plan_months INTEGER NOT NULL CHECK(plan_months BETWEEN 1 AND 3),
                days INTEGER NOT NULL,
                amount_toman INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                decided_by TEXT,
                decision_note TEXT
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_owner_payment_status ON owner_payment_requests(status,id)")


def create_request(path, user_id, group_id, months):
    months = int(months)
    if months not in PLANS:
        raise ValueError("Only 1, 2, or 3 month plans are available")
    plan = PLANS[months]
    now = datetime.now(timezone.utc).isoformat()
    with _connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        pending = db.execute(
            """SELECT id,plan_months FROM owner_payment_requests
               WHERE user_id=? AND group_id=? AND status='pending'
               ORDER BY id DESC LIMIT 1""",
            (str(user_id), str(group_id)),
        ).fetchone()
        if pending and int(pending["plan_months"]) == months:
            db.commit()
            return int(pending["id"])
        if pending:
            db.execute(
                """UPDATE owner_payment_requests SET status='superseded',updated_at=?,
                   decision_note='جایگزین‌شده با درخواست پلن جدید' WHERE id=? AND status='pending'""",
                (now, int(pending["id"])),
            )
        cur = db.execute(
            """INSERT INTO owner_payment_requests
               (user_id,group_id,plan_months,days,amount_toman,status,created_at,updated_at)
               VALUES(?,?,?,?,?,'pending',?,?)""",
            (str(user_id), str(group_id), months, plan["days"], plan["amount_toman"], now, now),
        )
        request_id = int(cur.lastrowid)
        db.commit()
        return request_id


def get_request(path, request_id):
    with _connect(path) as db:
        row = db.execute("SELECT * FROM owner_payment_requests WHERE id=?", (int(request_id),)).fetchone()
        return dict(row) if row else None


def decide_request(path, request_id, owner_id, status, note=""):
    if status not in ("approved", "rejected"):
        raise ValueError("Invalid payment request decision")
    now = datetime.now(timezone.utc).isoformat()
    with _connect(path) as db:
        cur = db.execute(
            """UPDATE owner_payment_requests
               SET status=?,updated_at=?,decided_by=?,decision_note=?
               WHERE id=? AND status='pending'""",
            (status, now, str(owner_id), str(note)[:500], int(request_id)),
        )
        return cur.rowcount == 1


def approve_and_extend_group(path, request_id, owner_id):
    """Atomically approve one pending request and extend its registered group."""
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    with _connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        request = db.execute(
            "SELECT * FROM owner_payment_requests WHERE id=? AND status='pending'",
            (int(request_id),),
        ).fetchone()
        if not request:
            db.rollback()
            return None
        group = db.execute(
            "SELECT access_until,trial_ends_at FROM groups WHERE chat_id=?",
            (str(request["group_id"]),),
        ).fetchone()
        if not group:
            db.rollback()
            raise ValueError("Group has not been registered")
        base = now_dt
        for field in ("access_until", "trial_ends_at"):
            raw = group[field]
            if raw:
                try:
                    current = datetime.fromisoformat(raw)
                    if current.tzinfo is None:
                        current = current.replace(tzinfo=timezone.utc)
                    if current > base:
                        base = current
                except ValueError:
                    pass
        until = base + timedelta(days=int(request["days"]))
        until_iso = until.isoformat()
        db.execute(
            "UPDATE groups SET access_until=? WHERE chat_id=?",
            (until_iso, str(request["group_id"])),
        )
        cur = db.execute(
            """UPDATE owner_payment_requests
               SET status='approved',updated_at=?,decided_by=?,decision_note=?
               WHERE id=? AND status='pending'""",
            (now, str(owner_id), "تأیید دستی مالک", int(request_id)),
        )
        if cur.rowcount != 1:
            db.rollback()
            return None
        db.commit()
        return {
            "request_id": int(request_id),
            "group_id": str(request["group_id"]),
            "user_id": str(request["user_id"]),
            "days": int(request["days"]),
            "plan_months": int(request["plan_months"]),
            "access_until": until_iso,
        }


def cancel_undelivered_request(path, request_id, note="پیام مالک ارسال نشد"):
    """Mark a request undeliverable when its private owner notification failed."""
    now = datetime.now(timezone.utc).isoformat()
    with _connect(path) as db:
        cur = db.execute(
            """UPDATE owner_payment_requests
               SET status='delivery_failed',updated_at=?,decision_note=?
               WHERE id=? AND status='pending'""",
            (now, str(note)[:500], int(request_id)),
        )
        return cur.rowcount == 1
