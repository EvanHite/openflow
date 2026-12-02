"""Putting text into the focused app.

Default is paste: your clipboard is saved, the text goes on it (marked so it stays out of
Win+V history and cloud clipboard), Ctrl+V is sent, then your clipboard is put back unless
something else changed it in the meantime. Paste keeps line breaks without ever pressing
Enter, so a chat box never sends early.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import time

from . import win32
from .config import Insert
from .win32 import kernel32, user32

log = logging.getLogger(__name__)

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
# Formats held as GDI objects or private handles, which can't be copied as bytes.
HANDLE_FORMATS = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}
SNAPSHOT_LIMIT = 64 * 1024 * 1024
RESTORE_DELAY = 0.35

_lock = threading.Lock()
_private_formats: list[tuple[int, bytes]] = []


def _no_history_formats() -> list[tuple[int, bytes]]:
    if not _private_formats:
        zero = (0).to_bytes(4, "little")
        for name in ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard"):
            fmt = user32.RegisterClipboardFormatW(name)
            if fmt:
                _private_formats.append((fmt, zero))
    return _private_formats


def _open() -> bool:
    for _ in range(25):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.01)
    return False


def _put(fmt: int, data: bytes) -> None:
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, max(1, len(data)))
    if not h:
        return
    p = kernel32.GlobalLock(h)
    if p:
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
    if not user32.SetClipboardData(fmt, h):
        kernel32.GlobalFree(h)


def snapshot() -> list[tuple[int, bytes]] | None:
    """Copy everything on the clipboard that can be copied. None means don't restore."""
    if not _open():
        return None
    try:
        items: list[tuple[int, bytes]] = []
        total = 0
        fmt = 0
        while True:
            fmt = user32.EnumClipboardFormats(fmt)
            if not fmt:
                break
            if fmt in HANDLE_FORMATS or 0x200 <= fmt <= 0x3FF:
                continue
            h = user32.GetClipboardData(fmt)
            if not h:
                continue
            size = kernel32.GlobalSize(h)
            if not size:
                continue
            total += size
            if total > SNAPSHOT_LIMIT:
                log.info("clipboard too large to save (%d MB), it will be replaced", total // 2**20)
                return None
            p = kernel32.GlobalLock(h)
            if not p:
                continue
            try:
                items.append((fmt, ctypes.string_at(p, size)))
            finally:
                kernel32.GlobalUnlock(h)
        return items
    finally:
        user32.CloseClipboard()


def _write(items: list[tuple[int, bytes]]) -> bool:
    if not _open():
        return False
    try:
        user32.EmptyClipboard()
        for fmt, data in items:
            _put(fmt, data)
        for fmt, data in _no_history_formats():
            _put(fmt, data)
        return True
    finally:
        user32.CloseClipboard()


def set_text(text: str) -> bool:
    return _write([(CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))])


def get_text() -> str:
    if not _open():
        return ""
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        p = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p) if p else ""
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def insert(text: str, exe: str, cfg: Insert) -> None:
    if not text:
        return
    with _lock:
        if cfg.method == "type":
            win32.type_unicode(text)
            return
        saved = snapshot() if cfg.restore_clipboard else None
        if not set_text(text):
            log.warning("clipboard busy, typing the text instead")
            win32.type_unicode(text)
            return
        seq = user32.GetClipboardSequenceNumber()
        chord = {k.lower(): v for k, v in cfg.paste_keys.items()}.get(exe.lower(), "ctrl+v")
        win32.send_chord(chord)
        if saved is not None:
            time.sleep(RESTORE_DELAY)
            if user32.GetClipboardSequenceNumber() == seq:
                _write(saved)
            else:
                log.info("clipboard changed after paste, leaving it alone")
