import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def _positive_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a whole number.") from None
    if value < minimum:
        raise RuntimeError(f"{name} must be at least {minimum}.")
    return value


API_ID = _positive_int("API_ID", 0)
API_HASH = _required("API_HASH")
BOT_TOKEN = _required("BOT_TOKEN")
OWNER_ID = _positive_int("OWNER_ID", 0)

DATA_DIR = Path(os.getenv("DATA_DIR", "data")).expanduser()
TEMP_DIR = Path(os.getenv("TEMP_DIR", "tmp")).expanduser()
MAX_INPUT_MB = _positive_int("MAX_INPUT_MB", 1800)
MAX_OUTPUT_MB = _positive_int("MAX_OUTPUT_MB", 1900)
MIN_FREE_DISK_MB = _positive_int("MIN_FREE_DISK_MB", 300)
MAX_JOB_SECONDS = _positive_int("MAX_JOB_SECONDS", 14400, 60)
MAX_DOWNLOAD_SECONDS = _positive_int("MAX_DOWNLOAD_SECONDS", 7200, 60)
MAX_UPLOAD_SECONDS = _positive_int("MAX_UPLOAD_SECONDS", 7200, 60)

if MAX_INPUT_MB > 2000:
    raise RuntimeError("MAX_INPUT_MB cannot exceed Telegram's 2000 MiB MTProto transfer ceiling.")
if MAX_OUTPUT_MB > 2000:
    raise RuntimeError("MAX_OUTPUT_MB cannot exceed Telegram's 2000 MiB MTProto transfer ceiling.")

DATA_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)
