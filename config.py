"""Configuration for MASIH GUARD BALE."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo
BASE_DIR = Path(__file__).resolve().parent
TOKEN = os.getenv('BALE_BOT_TOKEN', '').strip()
OWNER_RAW = os.getenv('BALE_OWNER_ID', '').strip()
OWNER_ID = int(OWNER_RAW) if OWNER_RAW.isdigit() else 0
TIMEZONE_NAME = os.getenv('TIMEZONE', 'Asia/Tehran').strip() or 'Asia/Tehran'
try:
    TIMEZONE = ZoneInfo(TIMEZONE_NAME)
except Exception:
    TIMEZONE = ZoneInfo('Asia/Tehran')
DB_PATH = Path(os.getenv('DATABASE_PATH', str(BASE_DIR / 'data' / 'masih_guard_bale.sqlite3')))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
OPENROUTER_API_KEY = os.getenv('OPENROUTER_API_KEY', '').strip()
OPENROUTER_MODEL = os.getenv('OPENROUTER_MODEL', 'openai/gpt-4o-mini').strip()
POLL_TIMEOUT = max(5, min(int(os.getenv('POLL_TIMEOUT', '25')), 50))
API_BASE = 'https://tapi.bale.ai/bot{token}/{method}'
