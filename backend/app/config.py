import json
import os
import threading
from pathlib import Path

HOME = Path.home()
PROJECT = Path(__file__).resolve().parents[2]
VAULT = Path(os.getenv("PAPERS_VAULT", HOME / "通用项目/Papers")).expanduser()
DATA = PROJECT / "data"
DATA.mkdir(parents=True, exist_ok=True)
SETTINGS_FILE = DATA / "settings.json"
TRANSLATIONS = DATA / "translations"
TRANSLATIONS.mkdir(parents=True, exist_ok=True)

DEFAULT_SETTINGS = {
    "protocol": "openai",
    "base_url": "https://api.deepseek.com",
    "model": "deepseek-chat",
    "api_key": "",
    "temperature": 0.2,
    "auto_translate_jump": True,
}

_lock = threading.Lock()


def load_settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.exists():
        try:
            s.update(json.loads(SETTINGS_FILE.read_text("utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    for env, key in [
        ("LLM_PROTOCOL", "protocol"),
        ("LLM_BASE_URL", "base_url"),
        ("LLM_MODEL", "model"),
        ("LLM_API_KEY", "api_key"),
    ]:
        if os.getenv(env):
            s[key] = os.environ[env]
    return s


def public_settings() -> dict:
    s = load_settings()
    s["has_key"] = bool(s.get("api_key"))
    s.pop("api_key", None)
    s["vault"] = str(VAULT)
    return s


def save_settings(patch: dict) -> dict:
    with _lock:
        s = load_settings()
        for k in ("protocol", "base_url", "model", "temperature", "auto_translate_jump"):
            if patch.get(k) is not None:
                s[k] = patch[k]
        if patch.get("api_key"):
            s["api_key"] = patch["api_key"]
        if patch.get("clear_key"):
            s["api_key"] = ""
        SETTINGS_FILE.write_text(json.dumps(s, ensure_ascii=False, indent=2), "utf-8")
    return public_settings()
