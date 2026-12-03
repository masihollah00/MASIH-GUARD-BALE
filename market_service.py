"""Market data integration for MASIH GUARD BALE.

Crypto: CoinGecko. Iranian local rates: Talasanj API.
Set TALASANJ_API_KEY for the provider's authenticated production quota.
"""
from __future__ import annotations

import html
import json
import os
import re
from datetime import datetime, timezone

import requests
from database import connect

CRYPTO_URL = "https://api.coingecko.com/api/v3/coins/markets"
IRAN_URL = "https://talasanj.info/api/v1/prices"
CRYPTO_IDS = (
    "bitcoin", "ethereum", "the-open-network", "solana", "binancecoin",
    "ripple", "dogecoin", "cardano", "tron", "avalanche-2", "polkadot",
    "chainlink", "litecoin", "bitcoin-cash", "stellar", "shiba-inu", "sui",
)
LABELS = {
    "bitcoin": ("بیت‌کوین", "BTC"), "ethereum": ("اتریوم", "ETH"),
    "the-open-network": ("تون‌کوین", "TON"), "solana": ("سولانا", "SOL"),
    "binancecoin": ("بایننس‌کوین", "BNB"), "ripple": ("ریپل", "XRP"),
    "dogecoin": ("دوج‌کوین", "DOGE"), "cardano": ("کاردانو", "ADA"),
    "tron": ("ترون", "TRX"), "avalanche-2": ("آوالانچ", "AVAX"),
    "polkadot": ("پولکادات", "DOT"), "chainlink": ("چین‌لینک", "LINK"),
    "litecoin": ("لایت‌کوین", "LTC"), "bitcoin-cash": ("بیت‌کوین‌کش", "BCH"),
    "stellar": ("استلار", "XLM"), "shiba-inu": ("شیبا اینو", "SHIB"),
    "sui": ("سویی", "SUI"),
}
ALIASES = {
    "bitcoin": ("btc", "bitcoin", "بیت کوین", "بیت‌کوین"),
    "ethereum": ("eth", "ethereum", "اتر", "اتریوم"),
    "the-open-network": ("ton", "toncoin", "the open network", "تون", "تون کوین", "تون‌کوین"),
    "solana": ("sol", "solana", "سول", "سولانا"),
    "binancecoin": ("bnb", "بایننس کوین", "بایننس‌کوین"),
    "ripple": ("xrp", "ripple", "ریپل"), "dogecoin": ("doge", "دوج", "دوج کوین"),
    "cardano": ("ada", "کاردانو"), "tron": ("trx", "ترون"),
    "avalanche-2": ("avax", "آوالانچ"), "polkadot": ("dot", "پولکادات"),
    "chainlink": ("link", "چین لینک", "چین‌لینک"), "litecoin": ("ltc", "لایت کوین", "لایت‌کوین"),
    "bitcoin-cash": ("bch", "بیت کوین کش"), "stellar": ("xlm", "استلار"),
    "shiba-inu": ("shib", "شیبا", "شیبا اینو"), "sui": ("sui", "سویی"),
}
CACHE_SECONDS = 60
STALE_SECONDS = 300
FORCE_COOLDOWN_SECONDS = 15
TIMEOUT = (4, 10)


def _now():
    return datetime.now(timezone.utc)


def _stamp(value=None):
    return (value or _now()).astimezone(timezone.utc).isoformat()


def _parse_time(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def init_market_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mg_market_quotes(
            provider TEXT NOT NULL, asset TEXT NOT NULL, payload TEXT NOT NULL,
            updated_at TEXT NOT NULL, PRIMARY KEY(provider,asset)
        );
        CREATE TABLE IF NOT EXISTS mg_market_settings(
            chat_id TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mg_market_fetches(
            provider TEXT PRIMARY KEY, fetched_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mg_market_reply_limits(
            chat_id TEXT PRIMARY KEY, replied_at TEXT NOT NULL
        );
        """)


def market_enabled(chat_id):
    with connect() as db:
        row = db.execute("SELECT enabled FROM mg_market_settings WHERE chat_id=?", (str(chat_id),)).fetchone()
    return bool(row["enabled"]) if row else True


def group_vip_active(chat_id):
    """Paid VIP entitlement only; a free trial does not unlock premium market tools."""
    if chat_id is None:
        return False
    try:
        with connect() as db:
            row = db.execute("SELECT access_until FROM groups WHERE chat_id=?", (str(chat_id),)).fetchone()
    except Exception:
        return False
    if not row or not row["access_until"]:
        return False
    expires = _parse_time(row["access_until"])
    return bool(expires and expires > _now())


def set_market_enabled(chat_id, enabled):
    with connect() as db:
        db.execute(
            """INSERT INTO mg_market_settings(chat_id,enabled,updated_at) VALUES(?,?,?)
            ON CONFLICT(chat_id) DO UPDATE SET enabled=excluded.enabled,updated_at=excluded.updated_at""",
            (str(chat_id), int(bool(enabled)), _stamp()),
        )
    return bool(enabled)


def toggle_market_enabled(chat_id):
    return set_market_enabled(chat_id, not market_enabled(chat_id))


def allow_market_reply(chat_id, cooldown=45):
    now = _now()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT replied_at FROM mg_market_reply_limits WHERE chat_id=?", (str(chat_id),)).fetchone()
        previous = _parse_time(row["replied_at"]) if row else None
        if previous and (now - previous).total_seconds() < cooldown:
            db.rollback()
            return False
        db.execute(
            """INSERT INTO mg_market_reply_limits(chat_id,replied_at) VALUES(?,?)
            ON CONFLICT(chat_id) DO UPDATE SET replied_at=excluded.replied_at""",
            (str(chat_id), _stamp(now)),
        )
        db.commit()
    return True


def detect_market_query(message):
    raw = str(message or "").casefold().replace("ي", "ی").replace("ك", "ک")
    normalized = " ".join(raw.split())
    crypto = []
    for asset, aliases in ALIASES.items():
        for alias in aliases:
            if alias.isascii():
                matched = re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", normalized)
            else:
                matched = alias in normalized
            if matched:
                crypto.append(asset)
                break
    asks = any(x in normalized for x in ("قیمت", "نرخ", "چنده", "چند است", "چقدر", "price", "rate"))
    gold = any(x in normalized for x in ("طلا", "طلای ۱۸", "طلای 18", "gold", "گرم طلا"))
    dollar = any(x in normalized for x in ("دلار", "ارز", "usd", "دلار آزاد", "نرخ دلار", "یورو", "پوند"))
    generic = any(x in normalized for x in ("رمزارز", "کریپتو", "crypto", "بازار", "قیمت‌ها", "قیمت ها"))
    return {
        "requested": bool(crypto or gold or dollar or (asks and generic)),
        "crypto": list(dict.fromkeys(crypto)), "gold": gold, "dollar": dollar, "asks": asks,
    }


def _read_cache(provider):
    with connect() as db:
        rows = db.execute("SELECT asset,payload,updated_at FROM mg_market_quotes WHERE provider=?", (provider,)).fetchall()
    result = {}
    for row in rows:
        try:
            item = json.loads(row["payload"])
            item["_cached_at"] = row["updated_at"]
            result[row["asset"]] = item
        except (ValueError, TypeError):
            continue
    return result


def _write_cache(provider, quotes):
    stamp = _stamp()
    with connect() as db:
        for asset, item in quotes.items():
            db.execute(
                """INSERT INTO mg_market_quotes(provider,asset,payload,updated_at) VALUES(?,?,?,?)
                ON CONFLICT(provider,asset) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at""",
                (provider, asset, json.dumps(item, ensure_ascii=False), stamp),
            )
        db.execute(
            """INSERT INTO mg_market_fetches(provider,fetched_at) VALUES(?,?)
            ON CONFLICT(provider) DO UPDATE SET fetched_at=excluded.fetched_at""",
            (provider, stamp),
        )


def _last_fetch(provider):
    with connect() as db:
        row = db.execute("SELECT fetched_at FROM mg_market_fetches WHERE provider=?", (provider,)).fetchone()
    return _parse_time(row["fetched_at"]) if row else None


def _provider_snapshot(provider, fetcher, force=False, cache_seconds=CACHE_SECONDS, force_cooldown=FORCE_COOLDOWN_SECONDS):
    now = _now()
    cached = _read_cache(provider)
    times = [_parse_time(x.get("last_updated") or x.get("_cached_at")) for x in cached.values()]
    times = [x for x in times if x]
    newest = max(times) if times else None
    age = (now - newest).total_seconds() if newest else None
    last_fetch = _last_fetch(provider)
    since_fetch = (now - last_fetch).total_seconds() if last_fetch else None
    if cached and since_fetch is not None and since_fetch < cache_seconds and not force:
        return {"quotes": cached, "cached": True,
                "stale": bool(age is None or age > STALE_SECONDS), "age_seconds": int(age or 0)}
    if force and cached and since_fetch is not None and since_fetch < force_cooldown:
        return {"quotes": cached, "cached": True, "stale": bool(age is None or age > STALE_SECONDS),
                "rate_limited": True, "age_seconds": int(age or 0)}
    try:
        fresh = fetcher()
        if not fresh:
            raise ValueError("provider returned no valid quotes")
        _write_cache(provider, fresh)
        return {"quotes": fresh, "cached": False, "stale": False, "age_seconds": 0}
    except Exception:
        if cached:
            return {"quotes": cached, "cached": True, "stale": bool(age is None or age > STALE_SECONDS),
                    "age_seconds": int(age or 0), "unavailable": True}
        raise


def _fetch_crypto():
    response = requests.get(
        CRYPTO_URL,
        params={"vs_currency": "usd", "ids": ",".join(CRYPTO_IDS),
                "price_change_percentage": "24h", "per_page": 100, "page": 1},
        headers={"Accept": "application/json", "User-Agent": "MASIH-GUARD-BALE/1.0"},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list):
        raise ValueError("Invalid CoinGecko response")
    quotes = {}
    for row in payload:
        asset = str(row.get("id") or "")
        price = row.get("current_price")
        if asset not in CRYPTO_IDS or price is None or float(price) <= 0:
            continue
        quotes[asset] = {
            "price": float(price), "change": row.get("price_change_percentage_24h"),
            "volume": row.get("total_volume"), "market_cap": row.get("market_cap"),
            "last_updated": row.get("last_updated") or _stamp(),
        }
    return quotes


def _fetch_iran():
    headers = {
        "Accept": "application/json", "User-Agent": "MASIH-GUARD-BALE/1.0",
        "X-Client-Name": "MASIH GUARD BALE",
        "X-Client-Url": "https://ble.ir/Masihgardbot",
    }
    api_key = os.getenv("TALASANJ_API_KEY", "").strip()
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    response = requests.get(IRAN_URL, headers=headers, timeout=TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    rates = payload.get("prices") or {}
    if isinstance(rates, list):
        rates = {str(x.get("id") or x.get("symbol") or x.get("asset") or ""): x for x in rates}
    mapping = {
        "gold_18": ("gram18", "gold_18", "gold18"),
        "usd": ("usd", "dollar", "usd_irr"),
        "eur": ("eur", "euro"),
        "coin_full": ("coin_full", "emami", "emami_coin"),
        "mazaneh": ("mazaneh",), "ounce": ("ounce", "gold_ounce"),
    }
    quotes = {}
    for asset, candidates in mapping.items():
        raw = next((rates.get(k) for k in candidates if rates.get(k) is not None), None)
        if raw is None:
            continue
        item = raw if isinstance(raw, dict) else {"price": raw}
        price = item.get("price") or item.get("value") or item.get("rate")
        if price is None:
            continue
        quotes[asset] = {
            "price": float(price),
            "change": item.get("change_pct", item.get("changePercent24h", item.get("change_percent"))),
            "last_updated": item.get("updated_at") or payload.get("updated_at") or _stamp(),
            "unit": "تومان",
        }
    if not quotes:
        raise ValueError("Talasanj returned no recognized Iran rates")
    return quotes


def market_snapshot(force=False):
    crypto = _provider_snapshot("coingecko", _fetch_crypto, force=force)
    try:
        has_key = bool(os.getenv("TALASANJ_API_KEY", "").strip())
        iran = _provider_snapshot(
            "talasanj", _fetch_iran, force=force,
            cache_seconds=60 if has_key else 7200,
            force_cooldown=15 if has_key else 7200,
        )
    except Exception as exc:
        iran = {"quotes": {}, "cached": False, "stale": False, "unavailable": True,
                "error": str(exc)[:160]}
    return {"crypto": crypto, "iran": iran, "updated_at": _stamp()}


def _money(value, toman=False):
    if toman:
        return format(int(round(float(value))), ",") + " تومان"
    value = float(value)
    if value >= 1:
        return "$" + format(value, ",.4f").rstrip("0").rstrip(".")
    return "$" + format(value, ".8f").rstrip("0").rstrip(".")


def _change(value):
    if value is None:
        return "تغییر ۲۴ساعته: نامشخص"
    value = float(value)
    icon = "🟢 ▲" if value > 0 else ("🔴 ▼" if value < 0 else "⚪")
    return f"{icon} {value:+.2f}% در ۲۴ ساعت"


def _provider_update_time(quotes):
    values = [_parse_time(item.get("last_updated")) for item in quotes.values()]
    values = [value for value in values if value]
    if not values:
        return "نامشخص"
    return max(values).strftime("%Y-%m-%d %H:%M:%S UTC")


def format_market_message(snapshot, selected=None, include_gold=True, include_dollar=True):
    crypto = snapshot.get("crypto") or {}
    iran = snapshot.get("iran") or {}
    crypto_quotes = crypto.get("quotes") or {}
    iran_quotes = iran.get("quotes") or {}
    selected = selected or list(CRYPTO_IDS)
    lines = ["📊 <b>تابلوی زنده بازار | MASIH GUARD</b>", "━━━━━━━━━━━━━━━━━━━━"]
    for asset in selected:
        item = crypto_quotes.get(asset)
        if not item:
            continue
        label, symbol = LABELS.get(asset, (asset, asset.upper()))
        lines.append(f"▫️ <b>{label} ({symbol})</b>: <b>{_money(item['price'])}</b> — {_change(item.get('change'))}")
    iran_assets = []
    if include_gold:
        iran_assets.extend(("gold_18", "coin_full", "mazaneh", "ounce"))
    if include_dollar:
        iran_assets.extend(("usd", "eur"))
    labels = {
        "gold_18": ("طلای ۱۸ عیار / هر گرم", True), "usd": ("دلار بازار آزاد", True),
        "eur": ("یورو بازار آزاد", True), "coin_full": ("سکه امامی", True),
        "mazaneh": ("مظنه طلا", True), "ounce": ("اونس جهانی", False),
    }
    if iran_assets:
        lines.append("\n🇮🇷 <b>بازار ایران</b>")
        for asset in iran_assets:
            item = iran_quotes.get(asset)
            if item:
                label, toman = labels[asset]
                lines.append(f"▫️ <b>{label}</b>: <b>{_money(item['price'], toman=toman)}</b> — {_change(item.get('change'))}")
        if iran.get("unavailable") and not iran_quotes:
            lines.append("⚠️ منبع نرخ ایران در دسترس نیست؛ قیمت ساختگی نمایش داده نمی‌شود.")
        if iran_quotes:
            lines.append("⏱ آخرین به‌روزرسانی نرخ ایران: " + _provider_update_time(iran_quotes))
        lines.append('منبع نرخ ایران: <a href="https://talasanj.info">طلاسنج</a>')
    movers = []
    for asset, item in crypto_quotes.items():
        if item.get("change") is not None:
            try:
                movers.append((float(item["change"]), asset))
            except (TypeError, ValueError):
                pass
    if len(movers) > 1:
        up = sorted((x for x in movers if x[0] > 0), reverse=True)[:3]
        down = sorted((x for x in movers if x[0] < 0))[:3]
        if up:
            lines.append("\n🚀 <b>بیشترین رشد در فهرست</b>")
            lines.extend(f"▫️ {LABELS[a][0]}: +{v:.2f}%" for v, a in up)
        if down:
            lines.append("\n📉 <b>بیشترین افت در فهرست</b>")
            lines.extend(f"▫️ {LABELS[a][0]}: {v:.2f}%" for v, a in down)
    if crypto_quotes:
        lines.append("\n⏱ آخرین به‌روزرسانی رمزارزها: " + _provider_update_time(crypto_quotes))
    lines.append("\n⏱ زمان ساخت گزارش: " + html.escape(snapshot.get("updated_at", "نامشخص")))
    for name, result in (("رمزارزها", crypto), ("نرخ ایران", iran)):
        if result.get("stale"):
            lines.append(f"⚠️ داده {name} قدیمی است (حدود {result.get('age_seconds', 0)} ثانیه).")
        elif result.get("cached"):
            lines.append(f"ℹ️ داده {name} از حافظه موقت خوانده شد.")
        elif result.get("unavailable") and name == "نرخ ایران":
            lines.append("⚠️ نرخ‌های ایران دریافت نشدند؛ TALASANJ_API_KEY را در تنظیمات هاست قرار بده.")
    lines.append("قیمت رمزارزها مرجع جهانی به دلار است؛ نرخ طلا و ارز ایران به تومان است. این پیام صرفاً اطلاعاتی است.")
    return "\n".join(lines)
