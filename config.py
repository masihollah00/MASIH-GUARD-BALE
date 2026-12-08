"""Configuration for MASIH GUARD BALE."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
# Load .env from the project directory (and current working directory) when present.
# Environment variables injected by the host always take precedence.
load_dotenv(BASE_DIR / ".env", override=False)
load_dotenv(override=False)

def _first_env(*names: str) -> str:
    for name in names:
        value = os.getenv(name)
        if value and value.strip():
            return value.strip()
    return ""

# Accept the documented name plus common legacy names used by hosting panels.
TOKEN = _first_env("BALE_BOT_TOKEN", "BALE_TOKEN", "BOT_TOKEN", "TOKEN")
OWNER_RAW = os.getenv("BALE_OWNER_ID", "").strip()
OWNER_ID = int(OWNER_RAW) if OWNER_RAW.isdigit() else 0
# Username fallback lets the owner bootstrap access when only their Bale
# username is known. Set BALE_OWNER_ID as well when the numeric ID is known.
OWNER_USERNAME = (os.getenv("BALE_OWNER_USERNAME") or "masih_Hack").strip().lstrip("@").casefold()
# Public Bale account shown in the panel and support center; separate from owner permissions.
SUPPORT_USERNAME = (os.getenv("BALE_SUPPORT_USERNAME") or "ma3ih_coder").strip().lstrip("@")
SUPPORT_PROFILE_URL = (os.getenv("BALE_SUPPORT_PROFILE_URL") or f"https://ble.ir/{SUPPORT_USERNAME}").strip()
TIMEZONE_NAME = os.getenv("TIMEZONE", "Asia/Tehran").strip() or "Asia/Tehran"
try:
    TIMEZONE = ZoneInfo(TIMEZONE_NAME)
except Exception:
    TIMEZONE = ZoneInfo("Asia/Tehran")

DB_PATH = Path(os.getenv("DATABASE_PATH", str(BASE_DIR / "data" / "masih_guard_bale.sqlite3")))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

# Share the exact AI service configuration used by the Telegram bot.
# Legacy OPENROUTER_* variables remain accepted for backwards compatibility.
AI_API_KEY = (os.getenv("AI_API_KEY") or os.getenv("OPENROUTER_API_KEY") or "").strip()
AI_BASE_URL = (
    os.getenv("AI_BASE_URL") or "https://openrouter.ai/api/v1"
).strip().rstrip("/")
AI_MODEL = (
    os.getenv("AI_MODEL") or os.getenv("OPENROUTER_MODEL") or "openai/gpt-4o-mini"
).strip()

POLL_TIMEOUT = max(5, min(int(os.getenv("POLL_TIMEOUT", "25")), 50))
API_BASE = "https://tapi.bale.ai/bot{token}/{method}"
