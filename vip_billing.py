"""Zarinpal billing primitives for MASIH GUARD BALE.

This module deliberately does not activate subscriptions from a browser redirect.
The caller must invoke verify_and_activate() server-side after receiving the
Zarinpal callback and must display success only when the returned result is paid.
"""
from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import requests

REQUEST_TIMEOUT = (5, 20)
API_BASE = "https://payment.zarinpal.com/pg/v4/payment"
SANDBOX_BASE = "https://sandbox.zarinpal.com/pg/v4/payment"

CASH_PLANS = {1: {"days": 30, "amount_toman": 30000}, 2: {"days": 60, "amount_toman": 60000}, 3: {"days": 90, "amount_toman": 90000}}


class BillingError(RuntimeError):
    pass


def _utcnow():
    return datetime.now(timezone.utc)


def _iso(value):
    return value.astimezone(timezone.utc).isoformat()


@contextmanager
def _db(db_path):
    db = sqlite3.connect(str(db_path), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=30000")
    try:
        with db:
            yield db
    finally:
        db.close()


def init_billing_db(db_path):
    """Create additive billing tables; never alters or deletes legacy tables."""
    with _db(db_path) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS vip_orders (
                order_id TEXT PRIMARY KEY,
                authority TEXT UNIQUE,
                user_id TEXT NOT NULL,
                group_id TEXT NOT NULL,
                plan_key TEXT NOT NULL,
                plan_days INTEGER NOT NULL CHECK(plan_days > 0),
                amount_toman INTEGER NOT NULL CHECK(amount_toman > 0),
                amount_rial INTEGER NOT NULL CHECK(amount_rial > 0),
                status TEXT NOT NULL DEFAULT 'creating'
                    CHECK(status IN ('creating','pending','paid','failed','expired')),
                ref_id TEXT,
                created_at TEXT NOT NULL,
                paid_at TEXT,
                verified_code INTEGER,
                last_error TEXT NOT NULL DEFAULT ''
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_vip_orders_user ON vip_orders(user_id, created_at)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_vip_orders_group ON vip_orders(group_id, created_at)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_vip_orders_status ON vip_orders(status)")


def create_payment(db_path, *, user_id, group_id, plan_key, days, amount_toman,
                   callback_url, description=None, mobile=None, sandbox=False):
    """Create a pending Zarinpal payment. Amount input is Toman; API gets Rial."""
    merchant_id = os.getenv("ZARINPAL_MERCHANT_ID", "").strip()
    if not merchant_id:
        raise BillingError("ZARINPAL_MERCHANT_ID is not configured")
    if not callback_url or not callback_url.startswith("https://"):
        raise BillingError("A public HTTPS callback URL is required")
    days = int(days)
    amount_toman = int(amount_toman)
    expected = {30: 30000, 60: 60000, 90: 90000}
    if days not in expected or amount_toman != expected[days]:
        raise BillingError("Invalid plan duration or amount")
    amount_rial = amount_toman * 10
    order_id = uuid.uuid4().hex
    now = _iso(_utcnow())
    with _db(db_path) as db:
        db.execute(
            """INSERT INTO vip_orders
            (order_id,user_id,group_id,plan_key,plan_days,amount_toman,amount_rial,status,created_at)
            VALUES(?,?,?,?,?,?,?,'creating',?)""",
            (order_id, str(user_id), str(group_id), str(plan_key), days,
             amount_toman, amount_rial, now),
        )

    base = SANDBOX_BASE if sandbox else API_BASE
    payload = {
        "merchant_id": merchant_id,
        "amount": amount_rial,
        "callback_url": callback_url + ("&" if "?" in callback_url else "?") + urlencode({"order_id": order_id}),
        "description": (description or "اشتراک VIP ربات MASIH GUARD")[:255],
        "metadata": {"order_id": order_id, "mobile": mobile or ""},
    }
    try:
        response = requests.post(base + "/request.json", json=payload, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        body = response.json()
        data = body.get("data") or {}
        if int(data.get("code", -1)) != 100 or not data.get("authority"):
            errors = body.get("errors") or {}
            raise BillingError("Zarinpal request rejected: " + str(errors or data)[:500])
        authority = str(data["authority"])
        with _db(db_path) as db:
            db.execute(
                "UPDATE vip_orders SET authority=?,status='pending' WHERE order_id=? AND status='creating'",
                (authority, order_id),
            )
        start = "https://sandbox.zarinpal.com/pg/StartPay/" if sandbox else "https://payment.zarinpal.com/pg/StartPay/"
        return {"order_id": order_id, "authority": authority,
                "payment_url": start + authority, "amount_toman": amount_toman,
                "status": "pending"}
    except Exception as exc:
        with _db(db_path) as db:
            db.execute(
                "UPDATE vip_orders SET status='failed',last_error=? WHERE order_id=? AND status='creating'",
                (str(exc)[:1000], order_id),
            )
        if isinstance(exc, BillingError):
            raise
        raise BillingError("Could not create Zarinpal payment") from exc


def verify_and_activate(db_path, *, order_id, authority, sandbox=False):
    """Verify payment with Zarinpal, then atomically mark paid and extend group access.

    Safe to call repeatedly: an already-paid order never grants days twice.
    """
    merchant_id = os.getenv("ZARINPAL_MERCHANT_ID", "").strip()
    if not merchant_id:
        raise BillingError("ZARINPAL_MERCHANT_ID is not configured")
    with _db(db_path) as db:
        order = db.execute("SELECT * FROM vip_orders WHERE order_id=?", (str(order_id),)).fetchone()
    if not order:
        raise BillingError("Unknown order")
    if order["status"] == "paid":
        return {"paid": True, "already_processed": True, "ref_id": order["ref_id"]}
    if order["status"] != "pending" or not authority or authority != order["authority"]:
        raise BillingError("Order is not pending or authority does not match")

    base = SANDBOX_BASE if sandbox else API_BASE
    payload = {"merchant_id": merchant_id, "amount": int(order["amount_rial"]),
               "authority": str(authority)}
    try:
        response = requests.post(base + "/verify.json", json=payload, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        body = response.json()
        data = body.get("data") or {}
        code = int(data.get("code", -1))
        if code not in (100, 101):
            with _db(db_path) as db:
                db.execute(
                    "UPDATE vip_orders SET verified_code=?,last_error=? WHERE order_id=? AND status='pending'",
                    (code, str(body.get("errors") or data)[:1000], str(order_id)),
                )
            return {"paid": False, "code": code, "message": "پرداخت توسط زرین‌پال تأیید نشد."}
        ref_id = str(data.get("ref_id") or "")
        now = _utcnow()
        with _db(db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT * FROM vip_orders WHERE order_id=?", (str(order_id),)).fetchone()
            if current["status"] == "paid":
                db.commit()
                return {"paid": True, "already_processed": True, "ref_id": current["ref_id"]}
            if current["status"] != "pending" or current["authority"] != str(authority):
                db.rollback()
                raise BillingError("Order state changed during verification")
            group = db.execute(
                "SELECT access_until,trial_ends_at FROM groups WHERE chat_id=?",
                (current["group_id"],),
            ).fetchone()
            base_time = now
            if group:
                for field in ("access_until", "trial_ends_at"):
                    raw = group[field]
                    if raw:
                        try:
                            parsed = datetime.fromisoformat(raw)
                            if parsed.tzinfo is None:
                                parsed = parsed.replace(tzinfo=timezone.utc)
                            if parsed > base_time:
                                base_time = parsed
                        except ValueError:
                            pass
            until = _iso(base_time + timedelta(days=int(current["plan_days"])))
            if group:
                db.execute("UPDATE groups SET access_until=? WHERE chat_id=?",
                           (until, current["group_id"]))
            else:
                db.execute(
                    """INSERT INTO groups(chat_id,title,owner_id,settings_json,created_at,access_until)
                    VALUES(?,'','','{}',?,?)""",
                    (current["group_id"], _iso(now), until),
                )
            db.execute(
                """UPDATE vip_orders SET status='paid',ref_id=?,paid_at=?,verified_code=?
                WHERE order_id=? AND status='pending'""",
                (ref_id, _iso(now), code, str(order_id)),
            )
            db.commit()
        return {"paid": True, "already_processed": False, "ref_id": ref_id,
                "group_access_until": until}
    except requests.RequestException as exc:
        raise BillingError("Zarinpal verification service is temporarily unavailable") from exc


def list_orders(db_path, *, limit=30, status=None):
    limit = max(1, min(int(limit), 100))
    with _db(db_path) as db:
        if status:
            rows = db.execute(
                "SELECT * FROM vip_orders WHERE status=? ORDER BY created_at DESC LIMIT ?",
                (str(status), limit),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT * FROM vip_orders ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
    return [dict(row) for row in rows]
