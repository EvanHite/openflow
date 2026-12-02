"""Global hold-to-talk key, through a low-level keyboard hook on its own thread.

The hook callback only notes the key and hands an event to a queue, so it never keeps
Windows waiting. Rules while the hotkey is held:
- another key pressed (a shortcut like Right Ctrl+C) -> "combo", the dictation is dropped
- the cancel key (Esc) -> "cancel", and that Esc is swallowed so the app never sees it
"""

from __future__ import annotations

import ctypes
import logging
import threading
from collections.abc import Callable
from ctypes import wintypes

from . import win32
from .win32 import KBDLLHOOKSTRUCT, user32

log = logging.getLogger(__name__)

REINSTALL_MS = 5 * 60 * 1000  # Windows can silently drop a slow hook; re-arm it every 5 min.
MASK_VK = 0xE8  # unassigned key, tapped so a lone Win or Alt release doesn't open Start or menus


def parse_keys(spec: str) -> list[int]:
    keys = []
    for part in spec.lower().replace(" ", "").split("+"):
        if part not in win32.VK:
            raise ValueError(f"unknown key {part!r} in hotkey {spec!r}")
        keys.append(win32.VK[part])
    return keys


class HotkeyHook:
    def __init__(self, spec: str, cancel_key: str, on_event: Callable[[str], None]) -> None:
        self.keys = parse_keys(spec)
        self.cancel_vk = win32.VK.get(cancel_key.lower(), 0) if cancel_key else 0
        self.on_event = on_event
        self.held: set[int] = set()
        self.active = False
        self.swallow_up: set[int] = set()
        self.paused = False
        self._needs_mask = any(k in (0x5B, 0x5C, 0xA4, 0xA5, 0x12) for k in self.keys)
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._hook = None
        self._proc = win32.HOOKPROC(self._callback)  # keep a reference so it is never collected
        self._ready = threading.Event()

    @property
    def watch_vk(self) -> int:
        """The key the watchdog polls (the last key of the combo)."""
        return self.keys[-1]

    def all_held_now(self) -> bool:
        return all(win32.key_down_now(k) for k in self.keys)

    # -- hook ------------------------------------------------------------------------------

    def _callback(self, code: int, wparam: int, lparam: int) -> int:
        if code == 0:
            kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if kb.dwExtraInfo != win32.INJECT_TAG:
                if self._handle(kb.vkCode, wparam in (win32.WM_KEYDOWN, win32.WM_SYSKEYDOWN)):
                    return 1
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _handle(self, vk: int, down: bool) -> bool:
        """Returns True to swallow the key."""
        if not down and vk in self.swallow_up:
            self.swallow_up.discard(vk)
            return True
        if vk in self.keys:
            if down:
                if vk in self.held:
                    return False  # auto-repeat
                self.held.add(vk)
                if not self.active and not self.paused and self.held.issuperset(self.keys):
                    self.active = True
                    if self._needs_mask:
                        win32.send_keys([(MASK_VK, False), (MASK_VK, True)])
                    self.on_event("press")
            else:
                self.held.discard(vk)
                if self.active:
                    self.active = False
                    self.on_event("release")
            return False
        if down and self.active:
            if vk == self.cancel_vk:
                self.active = False
                self.swallow_up.add(vk)
                self.on_event("cancel")
                return True
            self.active = False
            self.on_event("combo")
        return False

    def reset(self) -> None:
        """Forget held keys (used by the watchdog after it ends a dictation)."""
        self.active = False
        self.held = {k for k in self.held if win32.key_down_now(k)}

    # -- thread ----------------------------------------------------------------------------

    def _install(self) -> None:
        self._hook = user32.SetWindowsHookExW(win32.WH_KEYBOARD_LL, self._proc, win32.kernel32.GetModuleHandleW(None), 0)
        if not self._hook:
            raise OSError(ctypes.get_last_error(), "SetWindowsHookExW failed")

    def _run(self) -> None:
        self._thread_id = win32.kernel32.GetCurrentThreadId()
        try:
            self._install()
        finally:
            self._ready.set()
        user32.SetTimer(None, 1, REINSTALL_MS, None)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == win32.WM_TIMER and not self.active:
                user32.UnhookWindowsHookEx(self._hook)
                self._install()
        if self._hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(5)
        if not self._hook:
            raise RuntimeError("could not install the keyboard hook")
        log.info("hotkey ready: hold %s", "+".join(k for k, v in win32.VK.items() if v in self.keys))

    def stop(self) -> None:
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, win32.WM_QUIT, 0, 0)
