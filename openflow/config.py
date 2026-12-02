"""Settings, read from %APPDATA%\\OpenFlow\\config.toml (created from config.example.toml)."""

from __future__ import annotations

import logging
import shutil
import tomllib
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path

from . import paths

log = logging.getLogger(__name__)


@dataclass
class Hotkey:
    key: str = "right_ctrl"
    min_hold_ms: int = 250
    max_seconds: int = 300
    cancel_key: str = "esc"


@dataclass
class Audio:
    device: str = ""


@dataclass
class Speech:
    device: str = "cpu"
    threads: int = 0
    unload_after_min: float = 0
    live_preview: bool = True
    full_pass_max_s: float = 12
    pause_ms: int = 600
    max_segment_s: float = 20


@dataclass
class Cleanup:
    enabled: bool = False
    model: str = "gemma4:e4b"
    style: str = "general"
    styling: str = "semi-formal"
    host: str = "http://127.0.0.1:11434"
    timeout_s: float = 3.0
    keep_alive: str = "60m"
    min_words: int = 3
    max_drift: float = 0.35


@dataclass
class Insert:
    method: str = "paste"
    restore_clipboard: bool = True
    trailing_space: bool = True
    paste_keys: dict[str, str] = field(default_factory=lambda: {"mintty.exe": "shift+insert"})


@dataclass
class Overlay:
    enabled: bool = True


@dataclass
class Debug:
    save_audio: bool = False
    log_level: str = "INFO"


@dataclass
class Config:
    hotkey: Hotkey = field(default_factory=Hotkey)
    audio: Audio = field(default_factory=Audio)
    speech: Speech = field(default_factory=Speech)
    cleanup: Cleanup = field(default_factory=Cleanup)
    insert: Insert = field(default_factory=Insert)
    overlay: Overlay = field(default_factory=Overlay)
    debug: Debug = field(default_factory=Debug)


def _merge(target: object, data: dict, where: str) -> None:
    known = {f.name: f for f in fields(target)}  # type: ignore[arg-type]
    for key, value in data.items():
        if key not in known:
            log.warning("unknown setting %s.%s ignored", where, key)
            continue
        current = getattr(target, key)
        if is_dataclass(current) and isinstance(value, dict):
            _merge(current, value, f"{where}.{key}" if where else key)
        else:
            setattr(target, key, value)


def load(path: Path | None = None) -> Config:
    path = path or paths.CONFIG_FILE
    cfg = Config()
    if not path.exists():
        return cfg
    try:
        with path.open("rb") as f:
            _merge(cfg, tomllib.load(f), "")
    except (tomllib.TOMLDecodeError, OSError) as exc:
        log.error("could not read %s (%s), using defaults", path, exc)
    return cfg


def set_value(dotted: str, raw: str, path: Path | None = None) -> None:
    """Change one setting in place, keeping the file's comments: set_value("cleanup.enabled", "true").
    raw is a TOML value (true, 0, "text")."""
    import re

    path = path or paths.CONFIG_FILE
    section, _, key = dotted.partition(".")
    if not key:
        raise ValueError("use section.key, for example cleanup.enabled")
    tomllib.loads(f"x = {raw}")  # must be a valid TOML value
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    lines = text.splitlines()
    out, in_section, done = [], False, False
    header = re.compile(r"^\s*\[([^\]]+)\]\s*$")
    for line in lines:
        m = header.match(line)
        if m:
            if in_section and not done:
                out.append(f"{key} = {raw}")
                done = True
            in_section = m.group(1).strip() == section
        elif in_section and not done and re.match(rf"^\s*{re.escape(key)}\s*=", line):
            line, done = f"{key} = {raw}", True
        out.append(line)
    if not done:
        if not in_section:
            out += ["", f"[{section}]"]
        out.append(f"{key} = {raw}")
    new = "\n".join(out) + "\n"
    tomllib.loads(new)
    path.write_text(new, encoding="utf-8")


def ensure_user_files() -> None:
    """First run: copy the example settings and word list into %APPDATA%\\OpenFlow."""
    paths.ensure_dirs()
    if not paths.CONFIG_FILE.exists() and paths.EXAMPLE_CONFIG.exists():
        shutil.copyfile(paths.EXAMPLE_CONFIG, paths.CONFIG_FILE)
    if not paths.DICTIONARY_FILE.exists() and paths.EXAMPLE_DICTIONARY.exists():
        shutil.copyfile(paths.EXAMPLE_DICTIONARY, paths.DICTIONARY_FILE)
