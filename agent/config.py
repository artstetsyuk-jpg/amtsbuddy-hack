import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
VAULT_DIR = DATA_DIR / "vault"
OUTPUT_DIR = DATA_DIR / "output"
FORMS_DIR = BASE_DIR / "forms"

TZ = ZoneInfo("Europe/Vienna")


def ensure_dirs():
    for folder in (DATA_DIR, VAULT_DIR, OUTPUT_DIR, FORMS_DIR):
        folder.mkdir(parents=True, exist_ok=True)


ensure_dirs()

# Keys stay in the environment. Do not print them.
XAI_API_KEY = os.environ.get("XAI_API_KEY", "")
GROK_MODEL = os.environ.get("GROK_MODEL", "")
_base = os.environ.get("XAI_BASE_URL", "").strip()
XAI_BASE_URL = (_base or "https://api.x.ai/v1").rstrip("/")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
GMAIL_ADDRESS = os.environ.get("GMAIL_ADDRESS", "")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
