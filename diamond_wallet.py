"""MASIH DIAMOND wallet: atomic, auditable virtual credits (no cash-out or wagering)."""
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path


FIRST_START_BONUS = 50
REFERRAL_BONUS = 50
DAILY_BONUS = 5


def _connect(db_path):
    db = sqlite3.connect(str(db_path), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=30000")
    return db


def init_diamond_db(db_path):
    """Add wallet tables without modifying legacy tables."""
    with _connect(db_path) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS diamond_wallets(
                user_id TEXT PRIMARY KEY,
                balance INTEGER NOT NULL DEFAULT 0 CHECK(balance >= 0),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS diamond_ledger(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                amount INTEGER NOT NULL,
                reason TEXT NOT NULL,
                actor_id TEXT NOT NULL DEFAULT 'system',
                idempotency_key TEXT UNIQUE,
                created_at TEXT NOT NULL
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_diamond_ledger_user ON diamond_ledger(user_id,id DESC)")
        db.execute("""
            CREATE TABLE IF NOT EXISTS diamond_claims(
                user_id TEXT NOT NULL,
                claim_type TEXT NOT NULL,
                claimed_at TEXT NOT NULL,
                PRIMARY KEY(user_id,claim_type)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS diamond_daily_claims(
                user_id TEXT PRIMARY KEY,
                claimed_at TEXT NOT NULL
            )
        """)


def _ensure_wallet(db, user_id, now):
    db.execute(
        "INSERT OR IGNORE INTO diamond_wallets(user_id,balance,created_at,updated_at) VALUES(?,0,?,?)",
        (str(user_id), now, now),
    )


def get_balance(db_path, user_id):
    now = datetime.now(timezone.utc).isoformat()
    with _connect(db_path) as db:
        _ensure_wallet(db, user_id, now)
        row = db.execute("SELECT balance FROM diamond_wallets WHERE user_id=?", (str(user_id),)).fetchone()
        return int(row["balance"])


def grant_diamonds(db_path, user_id, amount, *, reason, actor_id="system", idempotency_key=None):
    amount = int(amount)
    if amount <= 0 or amount > 1_000_000_000:
        raise ValueError("Diamond amount must be between 1 and 1,000,000,000")
    user_id = str(user_id)
    now = datetime.now(timezone.utc).isoformat()
    with _connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _ensure_wallet(db, user_id, now)
        if idempotency_key and db.execute(
            "SELECT 1 FROM diamond_ledger WHERE idempotency_key=?", (str(idempotency_key),)
        ).fetchone():
            db.commit()
            row = db.execute("SELECT balance FROM diamond_wallets WHERE user_id=?", (user_id,)).fetchone()
            return {"granted": False, "balance": int(row["balance"]), "duplicate": True}
        db.execute(
            "INSERT INTO diamond_ledger(user_id,amount,reason,actor_id,idempotency_key,created_at) VALUES(?,?,?,?,?,?)",
            (user_id, amount, str(reason)[:200], str(actor_id), str(idempotency_key) if idempotency_key else None, now),
        )
        db.execute(
            "UPDATE diamond_wallets SET balance=balance+?,updated_at=? WHERE user_id=?",
            (amount, now, user_id),
        )
        row = db.execute("SELECT balance FROM diamond_wallets WHERE user_id=?", (user_id,)).fetchone()
        db.commit()
        return {"granted": True, "balance": int(row["balance"]), "duplicate": False}


def claim_first_start(db_path, user_id):
    user_id = str(user_id)
    now = datetime.now(timezone.utc).isoformat()
    with _connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _ensure_wallet(db, user_id, now)
        cur = db.execute(
            "INSERT OR IGNORE INTO diamond_claims(user_id,claim_type,claimed_at) VALUES(?,'first_start',?)",
            (user_id, now),
        )
        if cur.rowcount != 1:
            db.commit()
            row = db.execute("SELECT balance FROM diamond_wallets WHERE user_id=?", (user_id,)).fetchone()
            return {"claimed": False, "balance": int(row["balance"])}
        db.execute(
            "INSERT INTO diamond_ledger(user_id,amount,reason,actor_id,idempotency_key,created_at) VALUES(?,50,'پاداش اولین استارت','system',?,?)",
            (user_id, "first-start:" + user_id, now),
        )
        db.execute("UPDATE diamond_wallets SET balance=balance+50,updated_at=? WHERE user_id=?", (now, user_id))
        row = db.execute("SELECT balance FROM diamond_wallets WHERE user_id=?", (user_id,)).fetchone()
        db.commit()
        return {"claimed": True, "balance": int(row["balance"])}


def claim_daily(db_path, user_id):
    user_id = str(user_id)
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    with _connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _ensure_wallet(db, user_id, now)
        row = db.execute("SELECT claimed_at FROM diamond_daily_claims WHERE user_id=?", (user_id,)).fetchone()
        if row:
            try:
                previous = datetime.fromisoformat(row["claimed_at"])
                if previous.tzinfo is None:
                    previous = previous.replace(tzinfo=timezone.utc)
            except ValueError:
                previous = now_dt
            remaining = timedelta(hours=24) - (now_dt - previous)
            if remaining.total_seconds() > 0:
                balance = db.execute("SELECT balance FROM diamond_wallets WHERE user_id=?", (user_id,)).fetchone()["balance"]
                db.commit()
                return {"claimed": False, "balance": int(balance), "seconds_remaining": int(remaining.total_seconds())}
            db.execute("UPDATE diamond_daily_claims SET claimed_at=? WHERE user_id=?", (now, user_id))
        else:
            db.execute("INSERT INTO diamond_daily_claims(user_id,claimed_at) VALUES(?,?)", (user_id, now))
        db.execute(
            "INSERT INTO diamond_ledger(user_id,amount,reason,actor_id,idempotency_key,created_at) VALUES(?,5,'پاداش روزانه','system',?,?)",
            (user_id, "daily:" + user_id + ":" + now, now),
        )
        db.execute("UPDATE diamond_wallets SET balance=balance+5,updated_at=? WHERE user_id=?", (now, user_id))
        balance = db.execute("SELECT balance FROM diamond_wallets WHERE user_id=?", (user_id,)).fetchone()["balance"]
        db.commit()
        return {"claimed": True, "balance": int(balance), "seconds_remaining": 0}


def reward_referral(db_path, referrer_id, new_user_id):
    """Reward the inviter once per genuinely redeemed new-user referral."""
    return grant_diamonds(
        db_path, referrer_id, REFERRAL_BONUS, reason="پاداش دعوت موفق",
        idempotency_key="referral:" + str(new_user_id),
    )


def send_owner_gift(db_path, owner_id, user_id, amount, reason="هدیه مالک"):
    return grant_diamonds(
        db_path, user_id, amount, reason=reason, actor_id=str(owner_id),
        idempotency_key=None,
    )


def list_ledger(db_path, user_id, limit=20):
    limit = max(1, min(int(limit), 100))
    with _connect(db_path) as db:
        rows = db.execute(
            "SELECT amount,reason,actor_id,created_at FROM diamond_ledger WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (str(user_id), limit),
        ).fetchall()
    return [dict(row) for row in rows]


def redeem_group_subscription(db_path, user_id, group_id, months):
    """Atomically spend virtual diamonds for non-cash group subscription time."""
    months = int(months)
    if months < 1 or months > 12:
        raise ValueError("Subscription months must be between 1 and 12")
    cost = 400 + 200 * (months - 1)
    days = 30 * months
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    with _connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        _ensure_wallet(db, user_id, now)
        wallet = db.execute("SELECT balance FROM diamond_wallets WHERE user_id=?", (str(user_id),)).fetchone()
        if int(wallet["balance"]) < cost:
            db.rollback()
            return {"ok": False, "reason": "insufficient", "balance": int(wallet["balance"]), "cost": cost}
        group = db.execute("SELECT access_until,trial_ends_at FROM groups WHERE chat_id=?", (str(group_id),)).fetchone()
        if not group:
            db.rollback()
            return {"ok": False, "reason": "unknown_group", "balance": int(wallet["balance"]), "cost": cost}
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
        until = (base + timedelta(days=days)).isoformat()
        db.execute("UPDATE groups SET access_until=? WHERE chat_id=?", (until, str(group_id)))
        db.execute(
            "INSERT INTO diamond_ledger(user_id,amount,reason,actor_id,idempotency_key,created_at) VALUES(?,? ,? ,? ,NULL,?)",
            (str(user_id), -cost, f"خرید اشتراک {months} ماهه گروه با الماس", "self", now),
        )
        db.execute("UPDATE diamond_wallets SET balance=balance-?,updated_at=? WHERE user_id=?", (cost, now, str(user_id)))
        balance = db.execute("SELECT balance FROM diamond_wallets WHERE user_id=?", (str(user_id),)).fetchone()["balance"]
        db.commit()
        return {"ok": True, "cost": cost, "days": days, "balance": int(balance), "access_until": until}
