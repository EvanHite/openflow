"""Tray icon: pause, open settings, word list and logs, restart, quit."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable

from PIL import Image, ImageDraw

from . import paths

log = logging.getLogger(__name__)

IDLE, RECORDING, PAUSED = "#e9e9ec", "#ff5a52", "#7d7f86"


def _icon(color: str) -> Image.Image:
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    heights = (18, 34, 50, 34, 18)
    x = 7
    for h in heights:
        top = (size - h) // 2
        d.rounded_rectangle((x, top, x + 7, top + h), radius=3, fill=color)
        x += 11
    return img


class Tray:
    def __init__(self, on_pause: Callable[[bool], None], on_restart: Callable[[], None], on_quit: Callable[[], None]) -> None:
        import pystray

        self._pystray = pystray
        self.paused = False
        self._on_pause = on_pause
        self._on_restart = on_restart
        self._on_quit = on_quit
        self._images = {k: _icon(k) for k in (IDLE, RECORDING, PAUSED)}
        item = pystray.MenuItem
        menu = pystray.Menu(
            item("Pause", self._toggle_pause, checked=lambda _: self.paused),
            pystray.Menu.SEPARATOR,
            item("Settings", lambda: self._open(paths.CONFIG_FILE)),
            item("Word list", lambda: self._open(paths.DICTIONARY_FILE)),
            item("Logs", lambda: self._open(paths.LOG_DIR)),
            pystray.Menu.SEPARATOR,
            item("Restart", lambda: self._on_restart()),
            item("Quit", lambda: self._on_quit()),
        )
        self.icon = pystray.Icon("OpenFlow", self._images[IDLE], "OpenFlow", menu)

    def _open(self, path) -> None:
        try:
            os.startfile(path)  # noqa: S606
        except OSError as exc:
            log.warning("could not open %s: %s", path, exc)

    def _toggle_pause(self) -> None:
        self.paused = not self.paused
        self._on_pause(self.paused)
        self.icon.icon = self._images[PAUSED if self.paused else IDLE]
        self.icon.title = "OpenFlow (paused)" if self.paused else "OpenFlow"

    def set_recording(self, on: bool) -> None:
        if not self.paused:
            self.icon.icon = self._images[RECORDING if on else IDLE]

    def start(self) -> None:
        self.icon.run_detached()

    def stop(self) -> None:
        try:
            self.icon.stop()
        except Exception:  # noqa: BLE001
            pass


class NullTray:
    paused = False

    def set_recording(self, on: bool) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
