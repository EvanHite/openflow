"""The floating bar that shows live words while you hold the key.

It never takes focus and clicks pass through it. When hidden, its thread sleeps inside
Tk's event loop and costs nothing; the animation timer only runs while it is visible.
"""

from __future__ import annotations

import ctypes
import logging
import os
import threading
import tkinter as tk
from ctypes import wintypes
from tkinter import font as tkfont

from .win32 import user32

log = logging.getLogger(__name__)

GWL_EXSTYLE = -20
WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW = 0x8, 0x20, 0x80
WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x80000, 0x08000000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
HWND_TOPMOST = -1
SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x10, 0x40

KEY = "#010203"  # transparent key color for the rounded corners
BG = "#17181b"
EDGE = "#2a2c31"
TEXT = "#f2f2f3"
DIM = "#8b8d94"
BAR = "#f2f2f3"
REC = "#ff5a52"


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def _work_area() -> tuple[int, int, int, int]:
    mon = user32.MonitorFromWindow(user32.GetForegroundWindow(), 2)
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    if mon and ctypes.windll.user32.GetMonitorInfoW(mon, ctypes.byref(info)):
        r = info.rcWork
        return r.left, r.top, r.right, r.bottom
    return 0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


class Overlay:
    def __init__(self) -> None:
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="overlay", daemon=True)
        self.root: tk.Tk | None = None
        self._visible = False
        self._level = 0.0
        self._shown_level = 0.0
        self._text = ""
        self._mode = "listen"  # listen | loading | working
        self._phase = 0

    # -- thread-safe API (calls are queued onto the overlay thread by tkinter) ------------

    def start(self) -> None:
        self._thread.start()
        self._ready.wait(5)

    def _call(self, fn, *args) -> None:
        if self.root is not None:
            try:
                self.root.after(0, fn, *args)
            except (RuntimeError, tk.TclError):
                pass

    def show(self, loading: bool = False) -> None:
        self._text = ""
        self._level = 0.0
        self._mode = "loading" if loading else "listen"
        self._call(self._show)

    def set_text(self, text: str) -> None:
        self._text = text
        if self._mode == "loading":
            self._mode = "listen"

    def set_level(self, rms: float) -> None:
        self._level = rms

    def working(self) -> None:
        self._mode = "working"

    def hide(self) -> None:
        self._call(self._hide)

    def stop(self) -> None:
        self._call(self._quit)

    # -- overlay thread --------------------------------------------------------------------

    def _run(self) -> None:
        previous = user32.GetForegroundWindow()
        try:
            self.root = root = tk.Tk()
            root.withdraw()
            root.overrideredirect(True)
            root.configure(bg=KEY)
            root.attributes("-topmost", True)
            root.attributes("-transparentcolor", KEY)
            self.scale = root.winfo_fpixels("1i") / 96.0
            s = self.scale
            self.w, self.h = int(560 * s), int(76 * s)
            self.canvas = tk.Canvas(root, width=self.w, height=self.h, bg=KEY, highlightthickness=0, bd=0)
            self.canvas.pack()
            self.font = tkfont.Font(family="Segoe UI", size=11)
            self._draw_frame()
            root.update_idletasks()
            self.hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
            ex = user32.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE)
            user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_TOPMOST)
            # Windows can activate a new process's first window even while it is hidden.
            # Hand focus straight back to whatever had it.
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
            if previous and pid.value == os.getpid():
                user32.SetForegroundWindow(previous)
        except Exception:  # noqa: BLE001
            log.exception("overlay could not start")
            self.root = None
            self._ready.set()
            return
        self._ready.set()
        root.mainloop()

    def _round_rect(self, x0, y0, x1, y1, r, **kw):
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        return self.canvas.create_polygon(pts, smooth=True, **kw)

    def _draw_frame(self) -> None:
        s = self.scale
        c = self.canvas
        c.delete("all")
        self._round_rect(1, 1, self.w - 1, self.h - 1, int(22 * s), fill=BG, outline=EDGE, width=max(1, int(s)))
        self.bars = []
        x = int(26 * s)
        for _ in range(5):
            self.bars.append(c.create_rectangle(x, 0, x + int(4 * s), 0, fill=BAR, outline=""))
            x += int(8 * s)
        self.text_item = c.create_text(int(78 * s), self.h // 2, anchor="w", fill=TEXT, font=self.font, width=self.w - int(100 * s), text="")

    def _show(self) -> None:
        left, top, right, bottom = _work_area()
        x = left + (right - left - self.w) // 2
        y = bottom - self.h - int(28 * self.scale)
        self.root.geometry(f"{self.w}x{self.h}+{x}+{y}")
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, x, y, self.w, self.h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        if not self._visible:
            self._visible = True
            self._tick()

    def _hide(self) -> None:
        self._visible = False
        user32.ShowWindow(self.hwnd, SW_HIDE)
        self.canvas.itemconfigure(self.text_item, text="")

    def _quit(self) -> None:
        self.root.quit()

    def _tail(self, text: str) -> str:
        """Last two lines' worth of text, so the newest words are always on screen."""
        limit = (self.w - int(100 * self.scale)) * 2
        if self.font.measure(text) <= limit:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.font.measure("…" + text[mid:]) <= limit:
                hi = mid
            else:
                lo = mid + 1
        cut = text.find(" ", lo)
        return "…" + text[(cut + 1 if 0 <= cut < lo + 12 else lo):]

    def _tick(self) -> None:
        if not self._visible:
            return
        s = self.scale
        mid = self.h // 2
        self._phase += 1
        if self._mode == "working":
            for i, bar in enumerate(self.bars):
                on = (self._phase // 3) % 5 == i
                hh = int((7 if on else 3) * s)
                self.canvas.coords(bar, *self._bar_x(i), mid - hh, *self._bar_x(i, right=True), mid + hh)
                self.canvas.itemconfigure(bar, fill=BAR if on else DIM)
        else:
            target = min(1.0, (self._level * 18) ** 0.7)
            self._shown_level += (target - self._shown_level) * (0.55 if target > self._shown_level else 0.2)
            shape = (0.55, 0.85, 1.0, 0.85, 0.55)
            for i, bar in enumerate(self.bars):
                wobble = 0.85 + 0.15 * ((self._phase + i * 3) % 6) / 5
                hh = int(max(2.5, 17 * self._shown_level * shape[i] * wobble) * s)
                self.canvas.coords(bar, *self._bar_x(i), mid - hh, *self._bar_x(i, right=True), mid + hh)
                self.canvas.itemconfigure(bar, fill=REC if self._mode == "listen" else DIM)
        if self._mode == "loading" and not self._text:
            self.canvas.itemconfigure(self.text_item, text="Loading…", fill=DIM)
        else:
            self.canvas.itemconfigure(self.text_item, text=self._tail(self._text), fill=TEXT)
        self.root.after(33, self._tick)

    def _bar_x(self, i: int, right: bool = False) -> tuple[int]:
        s = self.scale
        x = int(26 * s) + i * int(8 * s)
        return (x + int(4 * s),) if right else (x,)


class NullOverlay:
    def start(self) -> None: ...
    def show(self, loading: bool = False) -> None: ...
    def set_text(self, text: str) -> None: ...
    def set_level(self, rms: float) -> None: ...
    def working(self) -> None: ...
    def hide(self) -> None: ...
    def stop(self) -> None: ...
