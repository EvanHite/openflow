"""The floating bar that shows your words while you hold the key.

A per-pixel-alpha layered window (the kind Windows uses for its own flyouts), drawn with
Pillow and pushed with UpdateLayeredWindow. That gives anti-aliased corners, a soft shadow,
a fade-and-rise when it appears, and words that fade in one by one at a steady pace even
when speech recognition delivers them in bursts.

It never takes focus and clicks pass through it. When hidden, its thread sleeps in
GetMessage and costs nothing; frames are only drawn while it is on screen or fading.
"""

from __future__ import annotations

import ctypes
import logging
import math
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm")

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW = 0x8, 0x20, 0x80
WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x80000, 0x08000000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
HWND_TOPMOST = -1
SWP_NOACTIVATE, SWP_NOSIZE, SWP_NOMOVE = 0x10, 0x1, 0x2
ULW_ALPHA = 2
AC_SRC_OVER, AC_SRC_ALPHA = 0, 1
WM_APP = 0x8000
QS_ALLINPUT = 0x04FF
PM_REMOVE = 1
WM_QUIT = 0x0012
WM_DEVICECHANGE, WM_POWERBROADCAST = 0x0219, 0x0218
PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC = 0x7, 0x12


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON),
    ]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte), ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.MsgWaitForMultipleObjects.argtypes = [wintypes.DWORD, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD, wintypes.DWORD]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HANDLE
user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

# Look, in logical pixels (scaled by the monitor's DPI).
WIDTH, HEIGHT = 580, 74
RADIUS = 22
SHADOW = 18
FONT_SIZE = 15
LINE_H = 22
TEXT_LEFT = 72
TEXT_RIGHT = 26
BG = (22, 22, 25)
EDGE = (255, 255, 255, 22)
TEXT = (245, 245, 247)
BAR = (245, 245, 247)

SHOW_MS, HIDE_MS = 130, 110
WORD_FADE_MS = 220
WORD_RISE = 3.0
FRAME_MS = 16
# An error message stays at least this long so it can be read, then leaves on its own.
ERROR_MIN_S, ERROR_MAX_S = 1.4, 3.0


def _ease_out(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def _load_font(px: int) -> ImageFont.FreeTypeFont:
    try:
        f = ImageFont.truetype(r"C:\Windows\Fonts\SegUIVar.ttf", px)
        try:
            f.set_variation_by_name("Regular")
        except Exception:  # noqa: BLE001
            pass
        return f
    except OSError:
        try:
            return ImageFont.truetype("segoeui.ttf", px)
        except OSError:
            return ImageFont.load_default()


@dataclass
class Word:
    text: str
    born: float


class Overlay:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._target: list[str] = []
        self._level = 0.0
        self._want_visible = False
        self._hide_at = 0.0  # auto-hide time for an error message, 0 when none
        self._error_until = 0.0
        self._hwnd = None
        # The bar's window is the app's only top-level window, so it is the one Windows tells
        # about device changes and waking from sleep. Called on the overlay thread; keep it quick.
        self.on_devices_changed = None
        self._thread_ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="overlay", daemon=True)
        self._wndproc = WNDPROC(self._proc)
        # overlay-thread state
        self._shown: list[Word] = []
        self._last_reveal = 0.0
        self._scroll = 0.0
        self._level_shown = 0.0
        self._anim_start = 0.0
        self._phase = "hidden"  # hidden | showing | visible | hiding
        self._scale = 0.0
        self._timer_res = False

    # -- API (any thread) ------------------------------------------------------------------

    def start(self) -> None:
        self._thread.start()
        self._thread_ready.wait(5)

    def _wake(self) -> None:
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_APP, 0, 0)

    def show(self, loading: bool = False) -> None:  # noqa: ARG002
        with self._lock:
            self._target = []
            self._want_visible = True
            self._hide_at = self._error_until = 0.0
        self._wake()

    def show_error(self, text: str) -> None:
        """Put a short message in the bar (for example when the mic won't open). It stays
        until the key is up, at least ERROR_MIN_S so it can be read, at most ERROR_MAX_S."""
        now = time.perf_counter()
        with self._lock:
            self._target = text.split()
            self._want_visible = True
            self._error_until = now + ERROR_MIN_S
            self._hide_at = now + ERROR_MAX_S
        self._level = 0.0
        self._wake()

    def set_text(self, text: str) -> None:
        with self._lock:
            self._target = text.split()

    def set_level(self, rms: float) -> None:
        self._level = rms

    def working(self) -> None:
        pass

    def hide(self) -> None:
        with self._lock:
            if self._error_until > time.perf_counter():
                self._hide_at = self._error_until
            else:
                self._want_visible = False
                self._hide_at = self._error_until = 0.0
        self._wake()

    def stop(self) -> None:
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_QUIT, 0, 0)

    # -- window ----------------------------------------------------------------------------

    def _proc(self, hwnd, msg, wparam, lparam):
        resumed = msg == WM_POWERBROADCAST and wparam in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC)
        if (msg == WM_DEVICECHANGE or resumed) and self.on_devices_changed is not None:
            try:
                self.on_devices_changed()
            except Exception:  # noqa: BLE001
                log.exception("device change handler failed")
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _run(self) -> None:
        try:
            hinst = kernel32.GetModuleHandleW(None)
            wc = WNDCLASSEXW(cbSize=ctypes.sizeof(WNDCLASSEXW), lpfnWndProc=self._wndproc, hInstance=hinst, lpszClassName="OpenFlowOverlay")
            user32.RegisterClassExW(ctypes.byref(wc))
            ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE
            self._hwnd = user32.CreateWindowExW(ex, "OpenFlowOverlay", "OpenFlow", WS_POPUP, 0, 0, 1, 1, None, None, hinst, None)
            if not self._hwnd:
                raise OSError(ctypes.get_last_error(), "CreateWindowExW failed")
            self._screen_dc = user32.GetDC(None)
            self._mem_dc = gdi32.CreateCompatibleDC(self._screen_dc)
            self._bitmap = None
        except Exception:  # noqa: BLE001
            log.exception("overlay could not start")
            self._thread_ready.set()
            return
        self._thread_ready.set()
        msg = wintypes.MSG()
        while True:
            animating = self._phase != "hidden" or self._want_visible
            if not animating:
                if user32.GetMessageW(ctypes.byref(msg), None, 0, 0) <= 0:
                    break
                if msg.message == WM_QUIT:
                    break
                user32.DispatchMessageW(ctypes.byref(msg))
                continue
            user32.MsgWaitForMultipleObjects(0, None, False, FRAME_MS, QS_ALLINPUT)
            quit_now = False
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                if msg.message == WM_QUIT:
                    quit_now = True
                    break
                user32.DispatchMessageW(ctypes.byref(msg))
            if quit_now:
                break
            try:
                self._frame()
            except Exception:  # noqa: BLE001
                log.exception("overlay frame failed")
                self._phase = "hidden"
                user32.ShowWindow(self._hwnd, SW_HIDE)
        self._set_timer_res(False)

    def _set_timer_res(self, on: bool) -> None:
        # 1 ms timer resolution only while animating, for even frame pacing.
        if on and not self._timer_res:
            winmm.timeBeginPeriod(1)
            self._timer_res = True
        elif not on and self._timer_res:
            winmm.timeEndPeriod(1)
            self._timer_res = False

    # -- layout and drawing ----------------------------------------------------------------

    def _place(self) -> None:
        """Pick the monitor under the focused window, size everything for its DPI."""
        mon = user32.MonitorFromWindow(user32.GetForegroundWindow(), 2)
        info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        user32.GetMonitorInfoW(mon, ctypes.byref(info))
        dpi_x, dpi_y = ctypes.c_uint(), ctypes.c_uint()
        try:
            ctypes.windll.shcore.GetDpiForMonitor(mon, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
            scale = dpi_x.value / 96.0
        except OSError:
            scale = 1.0
        if scale != self._scale:
            self._build(scale)
        r = info.rcWork
        self._x = r.left + (r.right - r.left - self._w) // 2
        self._y = r.bottom - self._h - int(14 * scale)

    def _build(self, scale: float) -> None:
        """Pre-render the static card (shadow, fill, edge) and the font for this DPI."""
        self._scale = s = scale
        pad = int(SHADOW * s)
        cw, ch = int(WIDTH * s), int(HEIGHT * s)
        self._w, self._h = cw + 2 * pad, ch + 2 * pad
        self._pad = pad
        self._card = (pad, pad, pad + cw, pad + ch)
        ss = 3  # supersample for smooth corners
        big = Image.new("RGBA", (self._w * ss, self._h * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        d.rounded_rectangle([c * ss for c in self._card], radius=int(RADIUS * s * ss), fill=BG + (255,), outline=EDGE, width=max(1, int(s * ss)))
        card = big.resize((self._w, self._h), Image.LANCZOS)
        shadow = Image.new("RGBA", (self._w, self._h), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shadow)
        off = int(5 * s)
        sd.rounded_rectangle((pad, pad + off, pad + cw, pad + ch + off), radius=int(RADIUS * s), fill=(0, 0, 0, 110))
        shadow = shadow.filter(ImageFilter.GaussianBlur(int(SHADOW * s * 0.55)))
        self._base = Image.alpha_composite(shadow, card)
        self._font = _load_font(int(FONT_SIZE * s))
        self._space = self._font.getlength(" ")
        self._line_h = int(LINE_H * s)
        self._text_box = (pad + int(TEXT_LEFT * s), pad + int(11 * s), pad + cw - int(TEXT_RIGHT * s), pad + ch - int(11 * s))
        self._widths: dict[str, float] = {}
        if self._bitmap:
            gdi32.DeleteObject(self._bitmap)
        bmi = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=self._w, biHeight=-self._h, biPlanes=1, biBitCount=32, biCompression=0)
        self._bits = ctypes.c_void_p()
        self._bitmap = gdi32.CreateDIBSection(self._mem_dc, ctypes.byref(bmi), 0, ctypes.byref(self._bits), None, 0)
        gdi32.SelectObject(self._mem_dc, self._bitmap)

    def _width(self, word: str) -> float:
        w = self._widths.get(word)
        if w is None:
            w = self._widths[word] = self._font.getlength(word)
        return w

    def _sync_words(self, now: float) -> None:
        with self._lock:
            target = list(self._target)
        shown = self._shown
        # words the recognizer revised in place: swap with a quick fade
        for i in range(min(len(shown), len(target))):
            if shown[i].text != target[i]:
                shown[i] = Word(target[i], now - WORD_FADE_MS * 0.0004)
        if len(shown) > len(target):
            del shown[len(target):]
        backlog = len(target) - len(shown)
        if backlog > 0:
            gap = 0.075 if backlog <= 2 else max(0.018, 0.16 / backlog)
            if now - self._last_reveal >= gap:
                shown.append(Word(target[len(shown)], now))
                self._last_reveal = now

    def _layout(self) -> list[tuple[Word, float, int]]:
        """(word, x, line) for every shown word, wrapping inside the text box."""
        x0, _, x1, _ = self._text_box
        width = x1 - x0
        out, x, line = [], 0.0, 0
        for w in self._shown:
            ww = self._width(w.text)
            if x > 0 and x + ww > width:
                line += 1
                x = 0.0
            out.append((w, x, line))
            x += ww + self._space
        return out

    def _frame(self) -> None:
        now = time.perf_counter()
        with self._lock:
            if self._hide_at and now >= self._hide_at:
                self._want_visible = False
                self._hide_at = self._error_until = 0.0
            want = self._want_visible
        # phase changes
        if want and self._phase in ("hidden", "hiding"):
            # a fresh dictation always starts with an empty bar, even mid fade-out
            self._shown = []
            self._scroll = 0.0
            if self._phase == "hidden":
                self._place()
                self._level_shown = 0.0
                user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
                user32.SetWindowPos(self._hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOSIZE | SWP_NOMOVE)
            self._phase, self._anim_start = "showing", now
            self._set_timer_res(True)
        elif not want and self._phase in ("showing", "visible"):
            self._phase, self._anim_start = "hiding", now

        t = (now - self._anim_start) * 1000
        if self._phase == "showing":
            k = _ease_out(t / SHOW_MS)
            alpha, rise = k, (1 - k) * 10
            if t >= SHOW_MS:
                self._phase = "visible"
        elif self._phase == "hiding":
            k = _ease_out(t / HIDE_MS)
            alpha, rise = 1 - k, -k * 4
            if t >= HIDE_MS:
                self._phase = "hidden"
                user32.ShowWindow(self._hwnd, SW_HIDE)
                self._set_timer_res(False)
                return
        else:
            alpha, rise = 1.0, 0.0

        if self._phase != "hiding":
            self._sync_words(now)
        img = self._draw(now)
        self._push(img, alpha, rise)

    def _draw(self, now: float) -> Image.Image:
        s = self._scale
        img = self._base.copy()
        d = ImageDraw.Draw(img)

        # level bars
        target = min(1.0, (self._level * 22) ** 0.65)
        self._level_shown += (target - self._level_shown) * (0.45 if target > self._level_shown else 0.18)
        cx0 = self._pad + int(26 * s)
        cy = self._pad + int(HEIGHT * s) // 2
        shape = (0.45, 0.75, 1.0, 0.75, 0.45)
        bw, gap = 3.2 * s, 7.0 * s
        for i, k in enumerate(shape):
            wob = 0.82 + 0.18 * math.sin(now * 9 + i * 1.7)
            hh = max(2.2 * s, 15 * s * self._level_shown * k * wob)
            x = cx0 + i * gap
            d.rounded_rectangle((x, cy - hh, x + bw, cy + hh), radius=bw / 2, fill=BAR + (255,))

        # words
        placed = self._layout()
        lines = (placed[-1][2] + 1) if placed else 1
        target_scroll = max(0, lines - 2) * self._line_h
        self._scroll += (target_scroll - self._scroll) * 0.22
        if abs(target_scroll - self._scroll) < 0.5:
            self._scroll = target_scroll
        x0, y0, x1, y1 = self._text_box
        box_h = y1 - y0
        mask = Image.new("L", (x1 - x0, box_h), 0)
        md = ImageDraw.Draw(mask)
        top_pad = (box_h - 2 * self._line_h) // 2 if lines >= 2 else (box_h - self._line_h) // 2
        for w, x, line in placed:
            y = top_pad + line * self._line_h - self._scroll
            if y < -self._line_h or y > box_h:
                continue
            age = (now - w.born) * 1000
            a = _ease_out(age / WORD_FADE_MS)
            if a <= 0.01:
                continue
            # fade words out quickly as their line scrolls off the top
            if y < top_pad:
                a *= max(0.0, 1 - (top_pad - y) / (self._line_h * 0.45))
                if a <= 0.01:
                    continue
            md.text((x, y + (1 - a) * WORD_RISE * s), w.text, font=self._font, fill=int(255 * a))
        img.paste(TEXT + (255,), (x0, y0, x1, y1), mask)
        return img

    def _push(self, img: Image.Image, alpha: float, rise: float) -> None:
        arr = np.asarray(img, dtype=np.uint16)
        a = arr[..., 3:4]
        bgra = np.empty((self._h, self._w, 4), dtype=np.uint8)
        bgra[..., 0:3] = (arr[..., 2::-1] * a // 255).astype(np.uint8)
        bgra[..., 3] = a[..., 0].astype(np.uint8)
        ctypes.memmove(self._bits, bgra.ctypes.data, bgra.nbytes)
        pt_dst = wintypes.POINT(self._x, int(self._y + rise * self._scale))
        size = wintypes.SIZE(self._w, self._h)
        pt_src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, max(0, min(255, int(alpha * 255))), AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(self._hwnd, self._screen_dc, ctypes.byref(pt_dst), ctypes.byref(size), self._mem_dc, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA)


class NullOverlay:
    def start(self) -> None: ...
    def show(self, loading: bool = False) -> None: ...
    def show_error(self, text: str) -> None: ...
    def set_text(self, text: str) -> None: ...
    def set_level(self, rms: float) -> None: ...
    def working(self) -> None: ...
    def hide(self) -> None: ...
    def stop(self) -> None: ...
