import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    d = Path(os.getenv("DATAPILOT_DATA", ROOT / "data"))
    d.mkdir(parents=True, exist_ok=True)
    return d


MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "50"))
SESSION_DAYS = int(os.getenv("SESSION_DAYS", "30"))
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0") == "1"
ALLOW_SIGNUP = os.getenv("ALLOW_SIGNUP", "1") == "1"


def allow_local_providers() -> bool:
    return os.getenv("ALLOW_LOCAL_PROVIDERS", "0") == "1"
