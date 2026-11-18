import os
import shutil
import tomllib
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "llm": {"model": "claude-sonnet-5-5", "effort": "low", "deeper_effort": "high",
            "max_tokens": 4000, "transcript_seconds": 120},
    "audio": {"system_apps": [], "mic": True, "mic_device": ""},
    "stt": {"model": "mlx-community/whisper-large-v3-turbo", "language": "en"},
    "screen": {"capture_display": 1},
    "server": {"port": 8765, "open_window": True},
    "overlay": {"enabled": False},
}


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
    if os.environ.get("ASIDE_NO_WINDOW"):
        cfg["server"]["open_window"] = False
    if os.environ.get("ASIDE_PORT"):
        cfg["server"]["port"] = int(os.environ["ASIDE_PORT"])
    cfg["root"] = str(ROOT)
    return cfg
