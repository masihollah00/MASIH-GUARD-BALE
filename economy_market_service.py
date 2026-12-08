"""Persistent MASIH DIAMOND, VIP order and live market features."""
import html, logging, os, sqlite3
from datetime import datetime, timezone
import requests
from config import DB_PATH, OWNER_ID, OWNER_USERNAME, TIMEZONE
from database import grant_access

log = logging.getLogger("masih-guard-economy")
http = requests.Session()
http.headers["User-Agent"] = "MASIH-GUARD-BALE/1.0"
PACKAGES = {30: 30000, 60: 60000, 90: 90000}
DIAMOND_PACKAGES = {30: 400, 60: 600, 90: 800}
COINS = {
    "ton": ("the-open-network", "TON"), "تون": ("the-open-network", "TON"),
    "btc": ("bitcoin", "BTC"), "bitcoin": ("bitcoin", "BTC"), "بیت کوین": ("bitcoin", "BTC"),
    "eth": ("ethereum", "ETH"), "ethereum": ("ethereum", "ETH"), "اتریوم": ("ethereum", "ETH"),
    "trx": ("tron", "TRX"), "ترون": ("tron", "TRX"),
    "sol": ("solana", "SOL"), "سولانا": ("solana", "SOL"),
    "xrp": ("ripple", "XRP"), "ریپل": ("ripple", "XRP"),
    "bnb": ("binancecoin", "BNB"), "بایننس": ("binancecoin", "BNB"),
}
FX_CURRENCIES = {
    "try": ("TRY", "لیر ترکیه"), "لیر": ("TRY", "لیر ترکیه"), "لیر ترکیه": ("TRY", "لیر ترکیه"),
    "eur": ("EUR", "یورو"), "یورو": ("EUR", "یورو"),
    "gbp": ("GBP", "پوند انگلیس"), "پوند": ("GBP", "پوند انگلیس"),
    "aed": ("AED", "درهم امارات"), "درهم": ("AED", "درهم امارات"),
    "chf": ("CHF", "فرانک سوئیس"), "فرانک": ("CHF", "فرانک سوئیس"),
    "jpy": ("JPY", "ین ژاپن"), "ین": ("JPY", "ین ژاپن"),
    "cad": ("CAD", "دلار کانادا"), "دلار کانادا": ("CAD", "دلار کانادا"),
    "aud": ("AUD", "دلار استرالیا"), "دلار استرالیا": ("AUD", "دلار استرالیا"),
    "inr": ("INR", "روپیه هند"), "روپیه": ("INR", "روپیه هند"),
    "sar": ("SAR", "ریال سعودی"), "ریال سعودی": ("SAR", "ریال سعودی"),
    "qar": ("QAR", "ریال قطر"), "ریال قطر": ("QAR", "ریال قطر"),
    "kwd": ("KWD", "دینار کویت"), "دینار کویت": ("KWD", "دینار کویت"),
    "cny": ("CNY", "یوان چین"), "یوان": ("CNY", "یوان چین"),
    "rub": ("RUB", "روبل روسیه"), "روبل": ("RUB", "روبل روسیه"),
    "sek": ("SEK", "کرون سوئد"), "کرون": ("SEK", "کرون سوئد"),
    "nok": ("NOK", "کرون نروژ"), "nzd": ("NZD", "دلار نیوزیلند"),
    "sgd": ("SGD", "دلار سنگاپور"), "دلار سنگاپور": ("SGD", "دلار سنگاپور"),
}

def db():
    x=sqlite3.connect(DB_PATH,timeout=30); x.row_factory=sqlite3.Row
    x.execute("PRAGMA journal_mode=WAL"); return x

def init_economy_market():
    with db() as x:
        x.executescript("""
        CREATE TABLE IF NOT EXISTS mg_wallets(user_id TEXT PRIMARY KEY,diamonds INTEGER NOT NULL DEFAULT 0,welcome_claimed INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mg_diamond_ledger(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id TEXT NOT NULL,amount INTEGER NOT NULL,reason TEXT NOT NULL,related_user TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mg_referrals(referred_id TEXT PRIMARY KEY,referrer_id TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mg_daily_claims(user_id TEXT NOT NULL,claim_date TEXT NOT NULL,created_at TEXT NOT NULL,PRIMARY KEY(user_id,claim_date));
        CREATE TABLE IF NOT EXISTS mg_vip_orders(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id TEXT NOT NULL,days INTEGER NOT NULL,price INTEGER NOT NULL,status TEXT NOT NULL DEFAULT 'pending',created_at TEXT NOT NULL,approved_at TEXT,approved_by TEXT);
        CREATE INDEX IF NOT EXISTS mg_ledger_user ON mg_diamond_ledger(user_id,id);
        CREATE INDEX IF NOT EXISTS mg_vip_status ON mg_vip_orders(status,id);
        """)

def ensure_tables():
    with db() as x:
        exists=x.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mg_wallets'").fetchone()
    if not exists:
        init_economy_market()

def now(): return datetime.now(timezone.utc).isoformat()
def wallet(x,uid):
    x.execute("INSERT OR IGNORE INTO mg_wallets(user_id,created_at) VALUES(?,?)",(str(uid),now()))
def balance(x,uid):
    r=x.execute("SELECT diamonds FROM mg_wallets WHERE user_id=?",(str(uid),)).fetchone()
    return int(r["diamonds"]) if r else 0
def credit(x,uid,n,reason,related=""):
    wallet(x,uid); x.execute("UPDATE mg_wallets SET diamonds=diamonds+? WHERE user_id=?",(int(n),str(uid)))
    x.execute("INSERT INTO mg_diamond_ledger(user_id,amount,reason,related_user,created_at) VALUES(?,?,?,?,?)",(str(uid),int(n),reason,str(related),now()))
def transfer_diamonds(sender_id, recipient_id, amount):
    """Atomically transfer virtual diamonds; return (success, sender_balance)."""
    sender_id, recipient_id, amount = str(sender_id), str(recipient_id), int(amount)
    if sender_id == recipient_id or amount < 1 or amount > 100000:
        return False, 0
    ensure_tables()
    with db() as x:
        x.execute("BEGIN IMMEDIATE")
        wallet(x, sender_id)
        wallet(x, recipient_id)
        cur = x.execute(
            "UPDATE mg_wallets SET diamonds=diamonds-? WHERE user_id=? AND diamonds>=?",
            (amount, sender_id, amount),
        )
        if cur.rowcount != 1:
            return False, balance(x, sender_id)
        x.execute(
            "INSERT INTO mg_diamond_ledger(user_id,amount,reason,related_user,created_at) VALUES(?,?,'user_transfer_out',?,?)",
            (sender_id, -amount, recipient_id, now()),
        )
        credit(x, recipient_id, amount, "user_transfer_in", sender_id)
        return True, balance(x, sender_id)


def owner(sender):
    u=str(sender.get("username") or sender.get("user_name") or "").lstrip("@").casefold()
    return bool((OWNER_ID and str(sender.get("id"))==str(OWNER_ID)) or (OWNER_USERNAME and u==OWNER_USERNAME))
def send(bot,c,text):
    bot.send_message(c,text,parse_mode="HTML")
def start_reward(uid,payload):
    with db() as x:
        # Serialize first-start and referral awards across concurrent updates.
        x.execute("BEGIN IMMEDIATE")
        wallet(x,uid)
        r=x.execute("SELECT welcome_claimed FROM mg_wallets WHERE user_id=?",(str(uid),)).fetchone()
        first=not bool(r["welcome_claimed"])
        if first:
            credit(x,uid,50,"first_start")
            x.execute("UPDATE mg_wallets SET welcome_claimed=1 WHERE user_id=?",(str(uid),))
        ref=""
        if payload.startswith("ref_"):
            candidate=payload[4:].strip()
            if first and candidate.isdigit() and candidate!=str(uid) and not x.execute("SELECT 1 FROM mg_referrals WHERE referred_id=?",(str(uid),)).fetchone():
                wallet(x,candidate)
                x.execute("INSERT INTO mg_referrals VALUES(?,?,?)",(str(uid),candidate,now()))
                credit(x,candidate,50,"successful_referral",str(uid)); ref=candidate
        return first,ref,balance(x,uid)
def daily(uid):
    date=datetime.now(TIMEZONE).date().isoformat()
    with db() as x:
        # Claim and credit must be one serialized transaction.
        x.execute("BEGIN IMMEDIATE")
        wallet(x,uid)
        try: x.execute("INSERT INTO mg_daily_claims VALUES(?,?,?)",(str(uid),date,now()))
        except sqlite3.IntegrityError: return False,balance(x,uid)
        credit(x,uid,5,"daily_reward"); return True,balance(x,uid)
def vip_text():
    return ("👑 <b>مرکز اشتراک ویژه | MASIH GUARD</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "با فعال‌سازی اشتراک ویژه، به قابلیت‌های تکمیلی و ظرفیت‌های بیشتر سامانه دسترسی خواهید داشت.\n\n"
            "🟦 <b>دوره یک‌ماهه:</b> ۳۰٬۰۰۰ تومان\n"
            "🟪 <b>دوره دوماهه:</b> ۶۰٬۰۰۰ تومان\n"
            "🟨 <b>دوره سه‌ماهه:</b> ۹۰٬۰۰۰ تومان\n\n"
            "برای ثبت درخواست، از بخش «پشتیبانی» در گفت‌وگوی خصوصی پیام ارسال کنید. "
            "فعال‌سازی فقط پس از بررسی و تأیید مالک انجام می‌شود.\n"
            "پرداخت خودکار در این نسخه فعال نیست؛ پیش از تأیید، هیچ اشتراکی فعال‌شده محسوب نمی‌شود.\n"
            "『 Masih Hackring 』")
def _market_stamp(value=None):
    if value:
        return str(value) + " (آخرین نرخ مرجع منتشرشده)"
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def market_one(q):
    key = str(q or "").strip().casefold()
    if key in COINS:
        coin, symbol = COINS[key]
        try:
            r = http.get(
                "https://api.coingecko.com/api/v3/simple/price",
                params={"ids": coin, "vs_currencies": "usd", "include_24hr_change": "true"},
                timeout=10,
            )
            r.raise_for_status()
            data = r.json()[coin]
            price = float(data["usd"])
            change = data.get("usd_24h_change")
            change_text = f"{float(change):+.2f}٪" if change is not None else "نامشخص"
            return (
                f"📈 <b>{symbol}</b>\nقیمت: <code>{price:,.8f} دلار آمریکا</code>\n"
                f"تغییرات ۲۴ ساعت گذشته: <b>{change_text}</b>\n"
                f"منبع: منبع قیمت رمزارزها | {_market_stamp()}"
            )
        except Exception:
            log.exception("Crypto market lookup failed for %s", symbol)
            return f"⚠️ قیمت زنده {symbol} فعلاً از منبع دریافت نشد؛ عدد حدسی نمایش داده نمی‌شود."

    if key in {"gold", "طلا", "طلای جهانی", "xau"}:
        try:
            r = http.get("https://api.gold-api.com/price/XAU", timeout=10)
            r.raise_for_status()
            data = r.json()
            price = float(data["price"])
            stamp = data.get("updatedAt") or data.get("timestamp")
            return (
                "🥇 <b>طلای جهانی XAU</b>\n"
                f"هر اونس تروا: <code>{price:,.2f} USD</code>\n"
                f"منبع: منبع قیمت طلای جهانی | {_market_stamp(stamp)}\n"
                "ℹ️ این نرخ طلای جهانی است، نه قیمت هر گرم طلای ۱۸ عیار بازار ایران."
            )
        except Exception:
            log.exception("Gold market lookup failed")
            return "⚠️ قیمت طلای جهانی فعلاً از منبع دریافت نشد؛ عدد حدسی نمایش داده نمی‌شود."

    if key in {"usd", "dollar", "دلار", "دلار آمریکا"}:
        try:
            r = http.get("https://open.er-api.com/v6/latest/USD", timeout=10)
            r.raise_for_status()
            data = r.json()
            if data.get("result") != "success":
                raise ValueError("FX provider did not return success")
            rates = data["rates"]
            labels = {"TRY": "لیر ترکیه", "EUR": "یورو", "GBP": "پوند", "CHF": "فرانک سوئیس",
                      "JPY": "ین ژاپن", "CAD": "دلار کانادا", "AUD": "دلار استرالیا",
                      "AED": "درهم امارات", "SAR": "ریال سعودی", "QAR": "ریال قطر",
                      "KWD": "دینار کویت", "CNY": "یوان چین", "INR": "روپیه هند",
                      "RUB": "روبل روسیه", "SGD": "دلار سنگاپور", "NZD": "دلار نیوزیلند"}
            lines = [f"۱ دلار آمریکا = <b>{float(rates[c]):,.4f} {labels[c]}</b>" for c in labels if c in rates]
            return (
                "💱 <b>نرخ مرجع ارزها</b>\n" + "\n".join(lines) +
                f"\nمنبع: منبع نرخ مرجع ارزها | {_market_stamp(data.get('time_last_update_utc'))}\n"
                "ℹ️ نرخ مرجع بین‌المللی و به‌روزرسانی دوره‌ای است؛ قیمت بازار آزاد و تومان ایران نیست."
            )
        except Exception:
            log.exception("USD reference rates lookup failed")
            return "⚠️ نرخ مرجع ارزها فعلاً دریافت نشد؛ عدد حدسی نمایش داده نمی‌شود."

    if key in FX_CURRENCIES:
        code, label = FX_CURRENCIES[key]
        try:
            r = http.get("https://open.er-api.com/v6/latest/USD", timeout=10)
            r.raise_for_status()
            data = r.json()
            if data.get("result") != "success":
                raise ValueError("FX provider did not return success")
            rate = float(data["rates"][code])
            return (
                f"💱 <b>{label} ({code})</b>\n"
                f"۱ دلار آمریکا = <code>{rate:,.4f} {code}</code>\n"
                f"منبع: ExchangeRate-API | {_market_stamp(data.get('time_last_update_utc'))}\n"
                "ℹ️ این نرخ مرجع جهانی و به‌روزرسانی دوره‌ای است، نه نرخ خریدوفروش بازار آزاد ایران یا قیمت تومانی."
            )
        except Exception:
            log.exception("FX reference lookup failed for %s", code)
            return f"⚠️ نرخ مرجع {label} فعلاً دریافت نشد؛ عدد حدسی نمایش داده نمی‌شود."

    return (
        "دارایی‌های پشتیبانی‌شده: تون، بیت‌کوین، اتریوم، ترون، سولانا، ریپل، بایننس، طلا، "
        "دلار، لیر، یورو، پوند، درهم، فرانک، ین، دلار کانادا و دلار استرالیا."
    )


def market_all():
    crypto_lines = []
    try:
        ids = ",".join(sorted({item[0] for item in COINS.values()}))
        r = http.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={"ids": ids, "vs_currencies": "usd", "include_24hr_change": "true"},
            timeout=12,
        )
        r.raise_for_status()
        data = r.json()
        shown = set()
        for coin, symbol in COINS.values():
            if symbol in shown:
                continue
            shown.add(symbol)
            item = data.get(coin) or {}
            if "usd" not in item:
                continue
            change = item.get("usd_24h_change")
            change_text = f"{float(change):+.2f}٪" if change is not None else "نامشخص"
            crypto_lines.append(
                f"📈 <b>{symbol}</b>: <code>{float(item['usd']):,.8f} USD</code> | ۲۴ساعت: {change_text}"
            )
        if not crypto_lines:
            crypto_lines.append("⚠️ قیمت رمزارزها از منبع دریافت نشد.")
    except Exception:
        log.exception("Batch crypto market lookup failed")
        crypto_lines.append("⚠️ منبع قیمت رمزارزها موقتاً پاسخ نمی‌دهد.")

    return (
        "📊 <b>نمای زنده بازار</b>\n━━━━━━━━━━━━━━━━━━━━\n"
        + "\n".join(crypto_lines)
        + "\n\n" + market_one("gold")
        + "\n\n" + market_one("usd")
        + "\n\nبرای نرخ یک مورد، نامش را بفرست؛ نمونه: «لیر»، «تون»، «طلا» یا «قیمت دلار». "
        "نرخ ارزها مرجع بین‌المللی و به‌روزرسانی دوره‌ای است؛ قیمت بازار آزاد تومان یا طلای ۱۸ عیار ایران محسوب نمی‌شود."
    )


def _market_intent(text):
    normalized = str(text or "").replace("ي", "ی").replace("ك", "ک").strip().casefold()
    normalized = " ".join(normalized.split())
    if not normalized:
        return None
    if normalized.startswith("/market"):
        parts = normalized.split(maxsplit=1)
        return ("all", "") if len(parts) == 1 else ("one", parts[1])

    all_phrases = {
        "ارز", "ارز بفرست", "ارزها", "قیمت", "قیمت ارز", "نرخ ارز", "بازار", "بازار ارز",
        "قیمت ها", "قیمت‌ها", "لیست ارز", "لیست قیمت", "بازار امروز",
        "قیمت بازار", "همه قیمت ها", "همه قیمت‌ها", "ارزها رو بفرست",
    }
    if normalized in all_phrases:
        return ("all", "")

    aliases = {
        "دلار آمریکا": "usd", "دلار": "usd", "usd": "usd", "dollar": "usd",
        "طلای جهانی": "gold", "طلا": "gold", "gold": "gold", "xau": "gold",
        "لیر ترکیه": "try", "لیر": "try", "try": "try", "lira": "try",
        "یورو": "eur", "eur": "eur", "پوند": "gbp", "gbp": "gbp",
        "درهم": "aed", "aed": "aed", "فرانک": "chf", "chf": "chf",
        "ین": "jpy", "jpy": "jpy", "دلار کانادا": "cad", "cad": "cad",
        "دلار استرالیا": "aud", "aud": "aud",
        "تون": "ton", "ton": "ton", "toncoin": "ton",
        "بیت کوین": "btc", "بیت‌کوین": "btc", "btc": "btc",
        "اتریوم": "eth", "eth": "eth", "ترون": "trx", "trx": "trx",
        "سولانا": "sol", "sol": "sol", "ریپل": "xrp", "xrp": "xrp",
        "بایننس": "bnb", "bnb": "bnb", "روپیه": "inr", "inr": "inr",
        "ریال سعودی": "sar", "sar": "sar", "ریال قطر": "qar", "qar": "qar",
        "دینار کویت": "kwd", "kwd": "kwd", "یوان": "cny", "cny": "cny",
        "روبل": "rub", "rub": "rub", "کرون": "sek", "sek": "sek",
        "nzd": "nzd", "sgd": "sgd", "دلار سنگاپور": "sgd",
    }
    if normalized in aliases:
        return ("one", aliases[normalized])

    intent_words = ("قیمت", "نرخ", "بفرست", "ارسال", "بازار", "چنده", "چند", "ارز")
    if any(word in normalized for word in intent_words):
        for alias in sorted(aliases, key=len, reverse=True):
            if alias in normalized:
                return ("one", aliases[alias])
    return None


def panel_content(section,uid):
    ensure_tables()
    if section=="diamonds":
        with db() as x: wallet(x,uid); b=balance(x,uid)
        return (f"💎 <b>کیف پول MASIH DIAMOND</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"موجودی قابل استفاده: <b>{b:,} الماس</b>\n\n"
                "🎁 پاداش شروع: <b>۵۰ الماس</b>\n"
                "👥 معرفی موفق: <b>۵۰ الماس</b>\n"
                "📅 پاداش روزانه: <b>۵ الماس</b>\n\n"
                "برای مدیریت کیف پول از فرمان‌های «الماس»، «پاداش روزانه»، «لینک دعوت»، "
                "«تاریخچه الماس» و «رتبه‌بندی الماس» استفاده کنید.\n"
                "خرید با الماس: «خرید اشتراک با الماس ۳۰»، «۶۰» یا «۹۰».\n"
                "انتقال: «انتقال الماس به شناسه مبلغ». هدیه الماس فقط در اختیار مالک اصلی است.\n"
                "『 Masih Hackring 』")
    if section=="vip": return vip_text()
    if section=="market": return market_all()
    return "بخش معتبر نیست."

def handle_economy_market_message(bot,message):
    chat=message.get("chat") or {}; sender=message.get("from") or message.get("from_user") or {}
    uid,chat_id=sender.get("id"),chat.get("id"); text=(message.get("text") or "").strip()
    if uid is None or chat_id is None or not text: return False
    is_owner=owner(sender)
    if text.startswith("/start") or text.startswith(("/diamonds","/daily","/referral","/diamondhistory","/gift ","/tip ","/vip","/buyvip","/market","/diamondtop")):
        ensure_tables()
    if text.startswith("/start"):
        payload=text.split(maxsplit=1)[1] if len(text.split(maxsplit=1))>1 else ""
        try:
            first,ref,b=start_reward(uid,payload)
            # Keep the existing /start greeting as the first response; the reward is visible via /diamonds.
            if ref:
                try: send(bot,ref,f"🎊 دعوت شما با موفقیت ثبت شد؛ ۵۰ الماس دریافت کردید. عضو معرفی‌شده: <code>{uid}</code>")
                except Exception: log.info("referrer notification failed")
        except Exception: log.exception("start reward failed")
        return False
    if text in {"/diamonds","الماس","موجودی الماس"}:
        with db() as x: wallet(x,uid); b=balance(x,uid)
        send(bot,chat_id,f"💎 <b>موجودی کیف پول شما</b>\n━━━━━━━━━━━━━━━━━━\nموجودی فعلی: <b>{b:,} الماس</b>"); return True
    if text in {"/daily","الماس روزانه","پاداش روزانه"}:
        ok,b=daily(uid); send(bot,chat_id,(f"🎁 <b>پاداش روزانه با موفقیت ثبت شد.</b>\n۵ الماس به کیف پول شما افزوده شد.\nموجودی جدید: <b>{b:,} الماس</b>" if ok else f"⏳ پاداش امروز قبلاً دریافت شده است.\nموجودی فعلی: <b>{b:,} الماس</b>")); return True
    if text in {"/referral","لینک دعوت","دعوت دوستان"}:
        username=os.getenv("BALE_BOT_PUBLIC_USERNAME","Masihgardbot").lstrip("@")
        send(bot,chat_id,f"👥 <b>پیوند دعوت اختصاصی شما</b>\n━━━━━━━━━━━━━━━━━━\n<code>https://ble.ir/{html.escape(username)}?start=ref_{uid}</code>\n\nبا شروع کار یک کاربر جدید از طریق این پیوند، ۵۰ الماس به معرف تعلق می‌گیرد. هر کاربر فقط یک‌بار قابل ثبت است."); return True
    if text=="/diamondhistory":
        labels={"first_start":"شروع","successful_referral":"دعوت","daily_reward":"روزانه","owner_gift":"هدیه مالک","user_transfer_in":"دریافت","user_transfer_out":"ارسال","vip_purchase":"خرید اشتراک ویژه","vip_purchase_refund":"بازگشت هزینه اشتراک ویژه"}
        with db() as x: rows=x.execute("SELECT amount,reason,created_at FROM mg_diamond_ledger WHERE user_id=? ORDER BY id DESC LIMIT 8",(str(uid),)).fetchall()
        lines=[f"• {r['amount']:+} 💎 | {labels.get(r['reason'],r['reason'])} | {r['created_at'][:16]}" for r in rows] or ["تراکنشی ثبت نشده."]
        send(bot,chat_id,"📜 <b>گردش حساب MASIH DIAMOND</b>\n━━━━━━━━━━━━━━━━━━\n"+"\n".join(lines)+"\n\n<i>نمایش شامل آخرین تراکنش‌های ثبت‌شده است.</i>"); return True
    if text.startswith("/gift "):
        p=text.split()
        if not is_owner: send(bot,chat_id,"⛔ <b>دسترسی غیرمجاز</b>\nثبت هدیه الماس از اختیارات انحصاری مالک اصلی سامانه است."); return True
        if len(p)!=3 or not p[1].isdigit() or not p[2].isdigit() or int(p[2])<1: send(bot,chat_id,"ساختار فرمان صحیح نیست.\nنمونه: «هدیه الماس شناسه کاربر مبلغ»"); return True
        with db() as x: credit(x,p[1],min(int(p[2]),1000000000),"owner_gift",str(uid)); b=balance(x,p[1])
        send(bot,chat_id,f"✅ {int(p[2]):,} الماس به <code>{p[1]}</code> هدیه شد. موجودی: <b>{b:,}</b>")
        try: send(bot,p[1],f"🎁 مالک {int(p[2]):,} الماس به حسابت هدیه داد.")
        except Exception: pass
        return True
    if text.startswith("/tip "):
        p=text.split()
        if len(p)!=3 or not p[1].isdigit() or not p[2].isdigit() or int(p[2])<1 or p[1]==str(uid) or int(p[2])>100000:
            send(bot,chat_id,"نمونه: «انتقال الماس به شناسه مبلغ» (حداکثر ۱۰۰٬۰۰۰)")
            return True
        n=int(p[2])
        ok, sender_balance = transfer_diamonds(uid, p[1], n)
        if not ok:
            send(bot,chat_id,"💎 انتقال انجام نشد؛ موجودی کافی نیست یا اطلاعات مقصد معتبر نیست.")
            return True
        send(bot,chat_id,f"✅ {n:,} الماس با موفقیت ارسال شد. موجودی جدید: <b>{sender_balance:,}</b>")
        return True
    if text in {"/vip","اشتراک ویژه"}: send(bot,chat_id,vip_text()); return True
    if text.startswith("/buyvip "):
        if chat.get("type") != "private":
            send(bot,chat_id,"برای خرید اشتراک با الماس، گفت‌وگوی خصوصی ربات را باز کنید."); return True
        p=text.split()
        try: days=int(p[1])
        except Exception: days=0
        if days not in DIAMOND_PACKAGES:
            send(bot,chat_id,"بسته‌های معتبر: «خرید اشتراک با الماس ۳۰»، «۶۰» یا «۹۰»"); return True
        cost=DIAMOND_PACKAGES[days]
        with db() as x:
            wallet(x,uid)
            cur=x.execute("UPDATE mg_wallets SET diamonds=diamonds-? WHERE user_id=? AND diamonds>=?",(cost,str(uid),cost))
            if cur.rowcount != 1:
                send(bot,chat_id,f"💎 برای این بسته به {cost} الماس نیاز داری. موجودی فعلی: {balance(x,uid):,}"); return True
            x.execute("INSERT INTO mg_diamond_ledger(user_id,amount,reason,related_user,created_at) VALUES(?,?,'vip_purchase',?,?)",(str(uid),-cost,str(days),now()))
        try:
            until=grant_access(uid,days)
        except Exception:
            log.exception("VIP diamond purchase activation failed")
            with db() as x: credit(x,uid,cost,"vip_purchase_refund",str(days))
            send(bot,chat_id,"⚠️ فعال‌سازی انجام نشد؛ الماس‌ها به حسابت برگشت داده شدند."); return True
        send(bot,chat_id,f"👑 اشتراک {days} روزه با {cost} الماس فعال شد.\nاعتبار تا: <b>{until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}</b>")
        return True
    if text.startswith("/vip "):
        if chat.get("type")!="private": send(bot,chat_id,"درخواست اشتراک ویژه را در گفت‌وگوی خصوصی ربات ثبت کنید."); return True
        p=text.split()
        try: days=int(p[1])
        except Exception: days=0
        if days not in PACKAGES: send(bot,chat_id,"بسته‌های معتبر: «درخواست اشتراک ۳۰»، «۶۰» یا «۹۰»"); return True
        with db() as x:
            old=x.execute("SELECT id FROM mg_vip_orders WHERE user_id=? AND status='pending' ORDER BY id DESC LIMIT 1",(str(uid),)).fetchone()
            if old:
                oid=int(old["id"]); created=False
                x.execute("UPDATE mg_vip_orders SET days=?,price=?,created_at=? WHERE id=? AND status='pending'",(days,PACKAGES[days],now(),oid))
            else:
                cur=x.execute("INSERT INTO mg_vip_orders(user_id,days,price,status,created_at) VALUES(?,?,?,'pending',?)",(str(uid),days,PACKAGES[days],now())); oid=cur.lastrowid; created=True
        send(bot,chat_id,f"👑 درخواست اشتراک ویژه شماره <b>#{oid}</b> {'ثبت شد' if created else 'در انتظار بررسی است'}.\nمدت: {days} روز | مبلغ: {PACKAGES[days]:,} تومان\nفعال‌سازی فقط پس از تأیید مالک انجام می‌شود.")
        if OWNER_ID:
            try: send(bot,OWNER_ID,f"🔔 درخواست اشتراک ویژه شماره {oid}\nکاربر: {uid}\nمدت: {days} روز | مبلغ: {PACKAGES[days]:,} تومان\nتأیید: «تأیید درخواست ویژه {oid}»")
            except Exception: log.exception("owner notify failed")
        return True
    if text.startswith("/vipapprove "):
        if not is_owner: send(bot,chat_id,"⛔ تأیید درخواست فقط در اختیار مالک اصلی ربات است."); return True
        p=text.split()
        if len(p)!=2 or not p[1].isdigit(): send(bot,chat_id,"نمونه: «تأیید درخواست ویژه شماره»"); return True
        # Claim the order before granting access so duplicate approvals cannot extend VIP twice.
        with db() as x:
            x.execute("BEGIN IMMEDIATE")
            cur=x.execute("UPDATE mg_vip_orders SET status='processing',approved_by=?,approved_at=? WHERE id=? AND status='pending'",
                          (str(uid),now(),int(p[1])))
            if cur.rowcount != 1:
                send(bot,chat_id,"درخواست پیدا نشد، یا قبلاً در حال بررسی/تعیین تکلیف است.")
                return True
            row=x.execute("SELECT user_id,days FROM mg_vip_orders WHERE id=? AND status='processing' AND approved_by=?",
                          (int(p[1]),str(uid))).fetchone()
            if not row:
                send(bot,chat_id,"⚠️ دریافت اطلاعات سفارش انجام نشد؛ وضعیت آن را بررسی کنید.")
                return True
            target,days=str(row["user_id"]),int(row["days"])
        try:
            until=grant_access(target,days)
        except Exception:
            log.exception("VIP order activation failed")
            with db() as x:
                x.execute("UPDATE mg_vip_orders SET status='pending',approved_at=NULL,approved_by=NULL WHERE id=? AND status='processing' AND approved_by=?",
                          (int(p[1]),str(uid)))
            send(bot,chat_id,"⚠️ فعال‌سازی اشتراک انجام نشد؛ سفارش به صف بررسی بازگشت.")
            return True
        with db() as x:
            cur=x.execute("UPDATE mg_vip_orders SET status='approved',approved_at=?,approved_by=? WHERE id=? AND status='processing' AND approved_by=?",
                          (now(),str(uid),int(p[1]),str(uid)))
            if cur.rowcount != 1:
                log.error("VIP order #%s changed after access grant; manual review required", p[1])
                send(bot,chat_id,"⚠️ وضعیت سفارش پس از فعال‌سازی نیازمند بررسی دستی است.")
                return True
        send(bot,chat_id,f"✅ سفارش #{p[1]} تأیید شد؛ {days} روز برای <code>{target}</code> فعال شد تا {until.astimezone(TIMEZONE):%Y/%m/%d %H:%M}.")
        try: send(bot,target,f"🎉 اشتراک VIP شما برای {days} روز فعال شد.")
        except Exception: log.exception("VIP user notify failed")
        return True
    if text == "/viporders":
        if not is_owner:
            send(bot,chat_id,"⛔ فقط مالک اجازه مشاهده سفارش‌ها را دارد."); return True
        with db() as x:
            rows=x.execute("SELECT id,user_id,days,price,created_at FROM mg_vip_orders WHERE status='pending' ORDER BY id LIMIT 25").fetchall()
        lines=[f"#{r['id']} | کاربر {r['user_id']} | {r['days']} روز | {r['price']:,} تومان | {r['created_at'][:16]}" for r in rows]
        send(bot,chat_id,"📋 <b>درخواست‌های VIP در انتظار</b>\n"+("\n".join(lines) if lines else "درخواستی وجود ندارد.")+"\n\nتأیید: «تأیید درخواست ویژه شماره»")
        return True
    if text.startswith("/vipreject "):
        if not is_owner:
            send(bot,chat_id,"⛔ فقط مالک اجازه رد سفارش را دارد."); return True
        p=text.split()
        if len(p)!=2 or not p[1].isdigit():
            send(bot,chat_id,"نمونه: «رد درخواست ویژه شماره»"); return True
        with db() as x:
            row=x.execute("SELECT user_id FROM mg_vip_orders WHERE id=? AND status='pending'",(int(p[1]),)).fetchone()
            if not row:
                send(bot,chat_id,"درخواست پیدا نشد یا قبلاً تعیین تکلیف شده."); return True
            target=str(row["user_id"])
            cur=x.execute("UPDATE mg_vip_orders SET status='rejected',approved_at=?,approved_by=? WHERE id=? AND status='pending'",(now(),str(uid),int(p[1])))
            if cur.rowcount != 1:
                send(bot,chat_id,"این درخواست هم‌زمان تغییر کرده و دیگر در وضعیت انتظار نیست.")
                return True
        send(bot,chat_id,f"درخواست #{p[1]} رد شد.")
        try: send(bot,target,f"درخواست VIP شماره #{p[1]} تأیید نشد. برای پیگیری با سازنده تماس بگیر.")
        except Exception: pass
        return True
    if text == "/diamondtop":
        with db() as x:
            rows=x.execute("SELECT user_id,diamonds FROM mg_wallets ORDER BY diamonds DESC,user_id LIMIT 10").fetchall()
        lines=[f"{i}. <code>{r['user_id']}</code> — <b>{int(r['diamonds']):,} 💎</b>" for i,r in enumerate(rows,1)]
        send(bot,chat_id,"🏆 <b>برترین دارندگان MASIH DIAMOND</b>\n"+("\n".join(lines) if lines else "هنوز داده‌ای ثبت نشده است."))
        return True
    market_intent = _market_intent(text)
    if market_intent:
        kind, query = market_intent
        send(bot, chat_id, market_all() if kind == "all" else market_one(query))
        return True
    return False
