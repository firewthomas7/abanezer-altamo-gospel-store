import os
from dotenv import load_dotenv

load_dotenv()


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


BOT_TOKEN = required("BOT_TOKEN")
try:
    ADMIN_ID = int(required("ADMIN_ID"))
except ValueError as exc:
    raise RuntimeError("ADMIN_ID must be a numeric Telegram user ID") from exc
if ADMIN_ID <= 0:
    raise RuntimeError("ADMIN_ID must be positive")
MAX_CONCURRENT_UPDATES = max(1, min(3, int(os.getenv("MAX_CONCURRENT_UPDATES", "2"))))
DATABASE_PATH = os.getenv("DATABASE_PATH", "").strip()
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
