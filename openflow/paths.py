"""Where OpenFlow keeps its files on this machine."""

import os
from pathlib import Path

APP_NAME = "OpenFlow"


def _env_dir(var: str, fallback: str) -> Path:
    base = os.environ.get(var) or str(Path.home() / fallback)
    return Path(base) / APP_NAME


# Settings and your word list (roams with the Windows profile).
CONFIG_DIR = _env_dir("APPDATA", "AppData/Roaming")
# Models and logs (machine local, large).
DATA_DIR = _env_dir("LOCALAPPDATA", "AppData/Local")

# OPENFLOW_CONFIG points at a different settings file (used by the tests).
CONFIG_FILE = Path(os.environ["OPENFLOW_CONFIG"]) if os.environ.get("OPENFLOW_CONFIG") else CONFIG_DIR / "config.toml"
DICTIONARY_FILE = CONFIG_DIR / "dictionary.txt"
MODELS_DIR = DATA_DIR / "models"
LOG_DIR = DATA_DIR / "logs"
DEBUG_AUDIO_DIR = DATA_DIR / "debug-audio"

REPO_DIR = Path(__file__).resolve().parent.parent
EXAMPLE_CONFIG = REPO_DIR / "config.example.toml"
EXAMPLE_DICTIONARY = REPO_DIR / "dictionary.example.txt"


def ensure_dirs() -> None:
    for d in (CONFIG_DIR, DATA_DIR, MODELS_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)
