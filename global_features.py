"""Additive GLOBAL feature services for MASIH GUARD BALE.

All tables are namespaced and created with IF NOT EXISTS. Existing tables,
menus, callbacks and moderation rules are intentionally left untouched.
"""
from __future__ import annotations

import hashlib
import html
import secrets
import time
from datetime import datetime, timedelta, timezone

import requests

from database import connect

MARKET_URL = "https://api.coingecko.com/api/v3/simple/price"
MARKET_ASSETS = ("bitcoin", "ethereum", "solana")
MARKET_TIMEOUT = (3, 8)


def _now():
    return datetime.now(timezone.utc)


def _iso(value=None):
    return (value or _now()).astimezone(timezone.utc).isoformat()


def init_global_features_db():
    """Create only new namespaced tables; never migrate or drop legacy tables."""
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mg_global_profiles(
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL,
            first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
            message_count INTEGER NOT NULL DEFAULT 0,
            points INTEGER NOT NULL DEFAULT 0,
            daily_points INTEGER NOT NULL DEFAULT 0,
            daily_date TEXT NOT NULL DEFAULT '',
            last_point_at TEXT,
            last_message_hash TEXT,
            last_message_at TEXT,
            risk_score INTEGER NOT NULL DEFAULT 0,
            risk_reason TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS mg_global_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL, user_id TEXT NOT NULL,
            body_hash TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_mg_global_events_recent
            ON mg_global_events(chat_id,user_id,created_at);
        CREATE TABLE IF NOT EXISTS mg_ai_memory_settings(
            scope_id TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mg_ai_memory_messages(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scope_id TEXT NOT NULL, user_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('user','assistant')),
            content TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_mg_ai_memory_recent
            ON mg_ai_memory_messages(scope_id,id);
        CREATE TABLE IF NOT EXISTS mg_referral_codes(
            code TEXT PRIMARY KEY, owner_id TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL, uses INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS mg_referral_events(
            new_user_id TEXT PRIMARY KEY, referrer_id TEXT NOT NULL,
            code TEXT NOT NULL, created_at TEXT NOT NULL,
            reward_days INTEGER NOT NULL DEFAULT 30
        );
        CREATE TABLE IF NOT EXISTS mg_market_cache(
            asset TEXT PRIMARY KEY, price_usd REAL NOT NULL,
            source TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mg_runtime_metrics(
            id INTEGER PRIMARY KEY CHECK(id=1), started_at TEXT NOT NULL,
            last_poll_at TEXT, last_error TEXT NOT NULL DEFAULT '',
            updates INTEGER NOT NULL DEFAULT 0, errors INTEGER NOT NULL DEFAULT 0
        );
        """)
        db.execute(
            "INSERT OR IGNORE INTO mg_runtime_metrics(id,started_at) VALUES(1,?)",
            (_iso(),),
        )


def record_global_message(chat_id, user_id, text=""):
    """Record aggregate activity, bounded XP and advisory spam signals."""
    if chat_id is None or user_id is None:
        return
    now = _now()
    stamp = _iso(now)
    day = now.date().isoformat()
    raw = str(text or "").strip()
    body_hash = hashlib.sha256(raw.casefold().encode("utf-8")).hexdigest() if raw else ""
    chat_id, user_id = str(chat_id), str(user_id)
    with connect() as db:
        db.execute(
            """INSERT OR IGNORE INTO mg_global_profiles
            (chat_id,user_id,first_seen,last_seen) VALUES(?,?,?,?)""",
            (chat_id, user_id, stamp, stamp),
        )
        row = db.execute(
            "SELECT * FROM mg_global_profiles WHERE chat_id=? AND user_id=?",
            (chat_id, user_id),
        ).fetchone()
        db.execute(
            "INSERT INTO mg_global_events(chat_id,user_id,body_hash,created_at) VALUES(?,?,?,?)",
            (chat_id, user_id, body_hash, stamp),
        )
        db.execute("DELETE FROM mg_global_events WHERE created_at<?",
                   (_iso(now - timedelta(days=7)),))
        recent = db.execute(
            """SELECT COUNT(*) AS n, SUM(CASE WHEN body_hash=? AND body_hash<>'' THEN 1 ELSE 0 END) AS dupes
            FROM mg_global_events WHERE chat_id=? AND user_id=? AND created_at>=?""",
            (body_hash, chat_id, user_id, _iso(now - timedelta(seconds=12))),
        ).fetchone()
        burst = int(recent["n"] or 0) >= 9
        duplicate = bool(recent["dupes"] or 0) >= 3
        reason = "ارسال پرتعداد در بازه کوتاه" if burst else (
            "تکرار سریع پیام یکسان" if duplicate else ""
        )
        risk_delta = 2 if burst else (1 if duplicate else 0)
        risk_score = min(100, int(row["risk_score"] or 0) + risk_delta)
        old_daily = int(row["daily_points"] or 0) if row["daily_date"] == day else 0
        last_point = row["last_point_at"]
        award = 0
        if not raw.startswith("/") and not reason and old_daily < 30:
            try:
                last_dt = datetime.fromisoformat(last_point) if last_point else None
            except ValueError:
                last_dt = None
            if last_dt is None or (now - last_dt).total_seconds() >= 30:
                award = 1
        db.execute(
            """UPDATE mg_global_profiles SET last_seen=?,message_count=message_count+1,
            points=points+?,daily_points=?,daily_date=?,last_point_at=?,
            last_message_hash=?,last_message_at=?,risk_score=?,risk_reason=?
            WHERE chat_id=? AND user_id=?""",
            (stamp, award, old_daily + award, day,
             stamp if award else last_point, body_hash or None, stamp,
             risk_score, reason or str(row["risk_reason"] or ""),
             chat_id, user_id),
        )


def global_stats(scope_id):
    with connect() as db:
        row = db.execute(
            """SELECT COUNT(*) AS users,COALESCE(SUM(message_count),0) AS messages,
            COALESCE(SUM(points),0) AS points,
            COALESCE(SUM(CASE WHEN last_seen>=? THEN 1 ELSE 0 END),0) AS active,
            COALESCE(SUM(CASE WHEN risk_score>=3 THEN 1 ELSE 0 END),0) AS flagged
            FROM mg_global_profiles WHERE chat_id=?""",
            (_iso(_now() - timedelta(days=7)), str(scope_id)),
        ).fetchone()
    return dict(row)


def leaderboard(scope_id, limit=10):
    with connect() as db:
        rows = db.execute(
            """SELECT user_id,points,message_count,risk_score FROM mg_global_profiles
            WHERE chat_id=? ORDER BY points DESC,message_count DESC LIMIT ?""",
            (str(scope_id), max(1, min(int(limit), 20))),
        ).fetchall()
    return [dict(row) for row in rows]


def toggle_ai_memory(scope_id):
    scope_id = str(scope_id)
    with connect() as db:
        row = db.execute(
            "SELECT enabled FROM mg_ai_memory_settings WHERE scope_id=?",
            (scope_id,),
        ).fetchone()
        enabled = not bool(row["enabled"]) if row else True
        db.execute(
            """INSERT INTO mg_ai_memory_settings(scope_id,enabled,updated_at) VALUES(?,?,?)
            ON CONFLICT(scope_id) DO UPDATE SET enabled=excluded.enabled,updated_at=excluded.updated_at""",
            (scope_id, int(enabled), _iso()),
        )
    return enabled


def ai_memory_enabled(scope_id):
    with connect() as db:
        row = db.execute(
            "SELECT enabled FROM mg_ai_memory_settings WHERE scope_id=?",
            (str(scope_id),),
        ).fetchone()
    return bool(row and row["enabled"])


def save_ai_exchange(scope_id, user_id, question, answer):
    """Persist only messages explicitly addressed to the assistant, when opted in."""
    if not ai_memory_enabled(scope_id):
        return False
    now = _iso()
    with connect() as db:
        db.executemany(
            """INSERT INTO mg_ai_memory_messages(scope_id,user_id,role,content,created_at)
            VALUES(?,?,?,?,?)""",
            [
                (str(scope_id), str(user_id), "user", str(question)[:3000], now),
                (str(scope_id), str(user_id), "assistant", str(answer)[:4000], now),
            ],
        )
        db.execute(
            """DELETE FROM mg_ai_memory_messages WHERE scope_id=? AND id NOT IN
            (SELECT id FROM mg_ai_memory_messages WHERE scope_id=? ORDER BY id DESC LIMIT 40)""",
            (str(scope_id), str(scope_id)),
        )
    return True


def get_ai_context(scope_id, limit=8):
    if not ai_memory_enabled(scope_id):
        return []
    with connect() as db:
        rows = db.execute(
            """SELECT role,content FROM mg_ai_memory_messages
            WHERE scope_id=? ORDER BY id DESC LIMIT ?""",
            (str(scope_id), max(2, min(int(limit), 16))),
        ).fetchall()
    return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]


def create_referral_code(owner_id):
    owner_id = str(owner_id)
    with connect() as db:
        row = db.execute(
            "SELECT code FROM mg_referral_codes WHERE owner_id=?", (owner_id,)
        ).fetchone()
        if row:
            return str(row["code"])
        for _ in range(8):
            code = secrets.token_urlsafe(6).replace("-", "").replace("_", "").upper()[:8]
            try:
                db.execute(
                    "INSERT INTO mg_referral_codes(code,owner_id,created_at) VALUES(?,?,?)",
                    (code, owner_id, _iso()),
                )
                return code
            except Exception:
                continue
    raise RuntimeError("Could not allocate a unique referral code")


def redeem_referral(new_user_id, code):
    """One-time first-seen referral; rewards inviter with 30 days, atomically."""
    new_user_id, code = str(new_user_id), str(code or "").strip().upper()
    if not code:
        return {"ok": False, "reason": "missing"}
    now = _now()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        referral = db.execute(
            "SELECT owner_id FROM mg_referral_codes WHERE code=?", (code,)
        ).fetchone()
        profile = db.execute(
            "SELECT first_seen FROM mg_global_profiles WHERE user_id=? ORDER BY first_seen LIMIT 1",
            (new_user_id,),
        ).fetchone()
        if not referral or not profile:
            db.rollback()
            return {"ok": False, "reason": "invalid"}
        referrer = str(referral["owner_id"])
        if referrer == new_user_id:
            db.rollback()
            return {"ok": False, "reason": "self"}
        try:
            first_seen = datetime.fromisoformat(profile["first_seen"])
            if first_seen.tzinfo is None:
                first_seen = first_seen.replace(tzinfo=timezone.utc)
        except Exception:
            db.rollback()
            return {"ok": False, "reason": "invalid"}
        if (now - first_seen).total_seconds() > 900:
            db.rollback()
            return {"ok": False, "reason": "not_new"}
        if db.execute("SELECT 1 FROM mg_referral_events WHERE new_user_id=?",
                      (new_user_id,)).fetchone():
            db.rollback()
            return {"ok": False, "reason": "used"}
        inviter = db.execute(
            "SELECT access_until,trial_ends_at FROM users WHERE user_id=?", (referrer,)
        ).fetchone()
        if not inviter:
            db.rollback()
            return {"ok": False, "reason": "unknown_referrer"}
        base = now
        for field in ("access_until", "trial_ends_at"):
            raw = inviter[field]
            if raw:
                try:
                    value = datetime.fromisoformat(raw)
                    if value.tzinfo is None:
                        value = value.replace(tzinfo=timezone.utc)
                    if value > base:
                        base = value
                except ValueError:
                    pass
        until = _iso(base + timedelta(days=30))
        db.execute("UPDATE users SET access_until=? WHERE user_id=?", (until, referrer))
        db.execute(
            "INSERT INTO mg_referral_events(new_user_id,referrer_id,code,created_at,reward_days) VALUES(?,?,?,?,30)",
            (new_user_id, referrer, code, _iso()),
        )
        db.execute("UPDATE mg_referral_codes SET uses=uses+1 WHERE code=?", (code,))
        db.commit()
    return {"ok": True, "referrer_id": referrer, "reward_days": 30, "access_until": until}


def market_snapshot(force=False):
    """Return timestamped CoinGecko spot quotes; stale cache is clearly marked."""
    now = _now()
    with connect() as db:
        rows = db.execute("SELECT * FROM mg_market_cache").fetchall()
    cache = {row["asset"]: dict(row) for row in rows}
    newest = max(
        (datetime.fromisoformat(v["updated_at"]) for v in cache.values()),
        default=datetime.min.replace(tzinfo=timezone.utc),
    )
    if not force and cache and (now - newest).total_seconds() < 60:
        return {"source": "CoinGecko", "cached": True, "updated_at": newest.isoformat(), "prices": cache}
    try:
        response = requests.get(
            MARKET_URL,
            params={"ids": ",".join(MARKET_ASSETS), "vs_currencies": "usd"},
            timeout=MARKET_TIMEOUT,
            headers={"Accept": "application/json", "User-Agent": "MASIH-GUARD-BALE/1.0"},
        )
        response.raise_for_status()
        data = response.json()
        stamp = _iso(now)
        fresh = {}
        with connect() as db:
            for asset in MARKET_ASSETS:
                price = float(data[asset]["usd"])
                db.execute(
                    """INSERT INTO mg_market_cache(asset,price_usd,source,updated_at)
                    VALUES(?,?,?,?) ON CONFLICT(asset) DO UPDATE SET
                    price_usd=excluded.price_usd,source=excluded.source,updated_at=excluded.updated_at""",
                    (asset, price, "CoinGecko", stamp),
                )
                fresh[asset] = {"asset": asset, "price_usd": price, "source": "CoinGecko", "updated_at": stamp}
        return {"source": "CoinGecko", "cached": False, "updated_at": stamp, "prices": fresh}
    except Exception:
        if cache:
            return {"source": "CoinGecko", "cached": True, "stale": True,
                    "updated_at": newest.isoformat(), "prices": cache}
        raise


def record_runtime_poll(update_count=1):
    with connect() as db:
        db.execute(
            """UPDATE mg_runtime_metrics SET last_poll_at=?,updates=updates+?
            WHERE id=1""",
            (_iso(), max(0, int(update_count))),
        )


def record_runtime_error(error):
    with connect() as db:
        db.execute(
            """UPDATE mg_runtime_metrics SET last_error=?,errors=errors+1 WHERE id=1""",
            (str(error)[:300],),
        )


def runtime_snapshot():
    with connect() as db:
        row = db.execute("SELECT * FROM mg_runtime_metrics WHERE id=1").fetchone()
    return dict(row) if row else {}


def format_market_message(snapshot):
    prices = snapshot.get("prices") or {}
    labels = {"bitcoin": "بیت‌کوین", "ethereum": "اتریوم", "solana": "سولانا"}
    lines = ["📈 <b>قیمت لحظه‌ای رمزارزها</b>", "منبع: CoinGecko | واحد: دلار آمریکا"]
    for asset in MARKET_ASSETS:
        item = prices.get(asset)
        if not item:
            continue
        lines.append(f"▫️ {labels[asset]}: <b>${float(item['price_usd']):,.4f}</b>")
    lines.append("زمان داده: " + html.escape(str(snapshot.get("updated_at") or "نامشخص")))
    if snapshot.get("stale"):
        lines.append("⚠️ منبع موقتاً در دسترس نیست؛ قیمت ذخیره‌شده و قدیمی نمایش داده شده است.")
    elif snapshot.get("cached"):
        lines.append("ℹ️ داده از حافظه موقت خوانده شد.")
    lines.append("نرخ ارز و طلا هنوز منبع داده معتبر متصل ندارند و در این بخش نمایش داده نمی‌شوند.")
    return "\n".join(lines)
