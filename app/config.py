import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


API_ID = int(_required("API_ID"))
API_HASH = _required("API_HASH")
BOT_TOKEN = _required("BOT_TOKEN")
OWNER_ID = int(_required("OWNER_ID"))

DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
TEMP_DIR = Path(os.getenv("TEMP_DIR", "tmp"))
MAX_ACTIVE_JOBS = max(1, int(os.getenv("MAX_ACTIVE_JOBS", "1")))
MAX_INPUT_MB = max(1, int(os.getenv("MAX_INPUT_MB", "1800")))
MAX_JOB_SECONDS = max(60, int(os.getenv("MAX_JOB_SECONDS", "14400")))

DATA_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)
