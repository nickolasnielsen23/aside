import json
import os
import shutil
import tomllib
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "llm": {"model": "claude-sonnet-5-5", "effort": "low", "deeper_effort": "high",
            "max_tokens": 4000, "transcript_seconds": 120, "prewarm": False},
    "audio": {"system_apps": [], "mic": True, "mic_device": ""},
    "stt": {"model": "mlx-community/whisper-large-v3-turbo", "language": "en"},
    "screen": {"capture_display": 1},
    "server": {"port": 8765, "open_window": True},
    "overlay": {"enabled": False},
    "limits": {"daily_cap_usd": 0.0},
    "ui": {"auto_ask": False, "prefetch_on_cue": False},
}


# settings.json (written by the UI) is flat; key -> (section, key) in the config dict.
SETTINGS_MAP = {
    "model": ("llm", "model"), "effort": ("llm", "effort"), "thinking": ("llm", "thinking"),
    "transcript_seconds": ("llm", "transcript_seconds"),
    "daily_cap_usd": ("limits", "daily_cap_usd"), "auto_ask": ("ui", "auto_ask"),
    "capture_display": ("screen", "capture_display"),
    "prefetch_on_cue": ("ui", "prefetch_on_cue"), "prewarm": ("llm", "prewarm"),
}
SETTINGS_PATH = ROOT / "settings.json"


def load_settings() -> dict:
    try:
        d = json.loads(SETTINGS_PATH.read_text())
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def apply_settings(cfg: dict, values: dict):
    for k, v in values.items():
        if k in SETTINGS_MAP:
            sec, key = SETTINGS_MAP[k]
            cfg.setdefault(sec, {})[key] = v


def load_config() -> dict:
    load_dotenv(ROOT / ".env")
    path = ROOT / "config.toml"
    example = ROOT / "config.example.toml"
    if not path.exists() and example.exists():
        shutil.copy(example, path)
    user = {}
    if path.exists():
        with open(path, "rb") as f:
            user = tomllib.load(f)
    cfg = {k: {**v, **user.get(k, {})} for k, v in DEFAULTS.items()}
    for k, v in user.items():
        cfg.setdefault(k, v)
    apply_settings(cfg, load_settings())
    if os.environ.get("ASIDE_TEST"):
        cfg["server"]["open_window"] = False
        cfg["overlay"]["enabled"] = False
    if os.environ.get("ASIDE_NO_WINDOW"):
        cfg["server"]["open_window"] = False
    if os.environ.get("ASIDE_PORT"):
        cfg["server"]["port"] = int(os.environ["ASIDE_PORT"])
    cfg["root"] = str(ROOT)
    return cfg
