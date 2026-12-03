"""The dictation state machine: press -> record -> release -> transcribe -> clean -> paste.

Events come from the hotkey hook as plain strings. The controller thread sleeps on its queue
when idle; while recording it wakes every 50 ms to run the watchdog (key really still held?
over the time cap?). Finishing a dictation happens on a separate thread, so you can start
the next one right away, and pastes go out in the order you spoke them.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import inject, paths, win32
from .asr import SpeechModel, StreamingTranscriber
from .cleanup import Cleaner, Target
from .config import Config
from .dictionary import Dictionary

log = logging.getLogger(__name__)

WATCHDOG_S = 0.05


@dataclass
class Dictation:
    pressed_at: float
    recorder: object
    transcriber: StreamingTranscriber
    released_at: float = 0.0
    why: str = ""
    meta: dict = field(default_factory=dict)


class Controller:
    def __init__(
        self,
        cfg: Config,
        model: SpeechModel,
        cleaner: Cleaner,
        overlay,
        tray,
        recorder_factory: Callable[[], object],
        held_now: Callable[[], bool] | None = None,
        on_watchdog: Callable[[], None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.model = model
        self.cleaner = cleaner
        self.overlay = overlay
        self.tray = tray
        self.recorder_factory = recorder_factory
        self.held_now = held_now  # None turns the stuck-key watchdog off (simulations)
        self.on_watchdog = on_watchdog
        self.paused = False
        self.current: Dictation | None = None
        self.events: queue.Queue[tuple[str, float]] = queue.Queue()
        self.finish_q: queue.Queue[Dictation | None] = queue.Queue()
        self.done = threading.Event()  # set after each dictation finishes (tests wait on it)
        self.last_text = ""
        self.last_stats: dict = {}
        self._dict_mtime = 0.0
        self._stop = False
        self._threads = [
            threading.Thread(target=self._loop, name="controller", daemon=True),
            threading.Thread(target=self._finisher, name="finisher", daemon=True),
        ]

    # -- wiring ----------------------------------------------------------------------------

    def start(self) -> None:
        for t in self._threads:
            t.start()

    def stop(self) -> None:
        self._stop = True
        self.events.put(("stop", time.perf_counter()))
        self.finish_q.put(None)

    def post(self, event: str) -> None:
        """Called from the hook thread; must stay instant."""
        self.events.put((event, time.perf_counter()))

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        if paused:
            self.post("cancel")
        log.info("paused" if paused else "resumed")

    # -- controller thread -----------------------------------------------------------------

    def _loop(self) -> None:
        misses = 0
        while not self._stop:
            try:
                event, t = self.events.get(timeout=WATCHDOG_S if self.current else None)
            except queue.Empty:
                d = self.current
                if d is None:
                    continue
                if time.perf_counter() - d.pressed_at > self.cfg.hotkey.max_seconds:
                    log.warning("hit the %ss recording cap, finishing", self.cfg.hotkey.max_seconds)
                    self._release(time.perf_counter(), "time cap")
                    if self.on_watchdog:
                        self.on_watchdog()
                    continue
                if self.held_now is not None:
                    misses = 0 if self.held_now() else misses + 1
                    if misses >= 2:
                        log.warning("hotkey is up but no release arrived, finishing")
                        self._release(time.perf_counter(), "watchdog")
                        if self.on_watchdog:
                            self.on_watchdog()
                        misses = 0
                continue
            try:
                if event == "press":
                    misses = 0
                    self._press(t)
                elif event == "release":
                    self._release(t, "release")
                elif event in ("cancel", "combo"):
                    self._cancel(event)
            except Exception:  # noqa: BLE001
                log.exception("error handling %s", event)
                self._cancel("error")

    def _press(self, t: float) -> None:
        if self.paused or self.current is not None:
            return
        # The bar goes up first: it should appear the instant the key goes down.
        self.overlay.show()
        transcriber = StreamingTranscriber(self.model, self.cfg.speech, on_update=self.overlay.set_text)
        recorder = self.recorder_factory()
        try:
            recorder.start(transcriber.feed, self.overlay.set_level)
        except Exception as exc:  # noqa: BLE001
            transcriber.abort()
            self.overlay.show_error("Can't open the microphone")
            log.error("could not open the microphone: %s", exc)
            return
        mic_ms = (time.perf_counter() - t) * 1000
        self.model.preload()
        if self.cfg.cleanup.enabled:
            self.cleaner.warm()
        self.current = Dictation(t, recorder, transcriber, meta={"mic_open_ms": mic_ms, "model_was_loaded": self.model.loaded})
        self.tray.set_recording(True)

    def _end_recording(self) -> Dictation | None:
        d, self.current = self.current, None
        if d is None:
            return None
        try:
            d.recorder.stop()
        except Exception:  # noqa: BLE001
            log.exception("error closing the microphone")
        self.tray.set_recording(False)
        return d

    def _release(self, t: float, why: str) -> None:
        if self.current is None:
            self.overlay.hide()  # e.g. a "can't open the microphone" message from this press
            return
        # The bar leaves the moment the key comes up; the text follows a beat later.
        self.overlay.hide()
        d = self._end_recording()
        d.transcriber.on_update = None  # a finishing dictation must not write into the next one's bar
        d.released_at, d.why = t, why
        if (t - d.pressed_at) * 1000 < self.cfg.hotkey.min_hold_ms:
            d.transcriber.abort()
            return
        self.finish_q.put(d)

    def _cancel(self, why: str) -> None:
        if self.current is None:
            return
        self.overlay.hide()
        d = self._end_recording()
        d.transcriber.on_update = None
        d.transcriber.abort()
        log.info("dictation dropped (%s)", why)

    # -- finisher thread -------------------------------------------------------------------

    def _reload_dictionary(self) -> None:
        try:
            mtime = paths.DICTIONARY_FILE.stat().st_mtime
        except OSError:
            return
        if mtime != self._dict_mtime:
            self._dict_mtime = mtime
            self.cleaner.dictionary = Dictionary.load(paths.DICTIONARY_FILE)

    def _finisher(self) -> None:
        while True:
            d = self.finish_q.get()
            if d is None:
                return
            try:
                self._finish(d)
            except Exception:  # noqa: BLE001
                log.exception("dictation failed")
            finally:
                self.done.set()

    def _finish(self, d: Dictation) -> None:
        tr = d.transcriber.finish()
        self.model.touch()
        if self.cfg.debug.save_audio and len(tr.audio):
            from .audio import write_wav

            write_wav(paths.DEBUG_AUDIO_DIR / time.strftime("%Y%m%d-%H%M%S.wav"), tr.audio)
        if not tr.text:
            log.info("no speech heard in %.1fs", tr.seconds)
            self.last_text = ""
            return
        exe, title = win32.foreground_app()
        self._reload_dictionary()
        if self.cfg.cleanup.enabled:
            res = self.cleaner.clean(tr.text, Target(exe, title))
        else:
            from .cleanup import Result, no_em_dashes, strip_fillers

            res = Result(no_em_dashes(strip_fillers(self.cleaner.dictionary.apply(tr.text))), False, "off", 0.0)
        text = res.text
        if text and self.cfg.insert.trailing_space and "\n" not in text and text[-1] in ".?!,:;":
            text += " "
        t_paste = time.perf_counter()
        inject.insert(text, exe, self.cfg.insert)
        done = time.perf_counter()
        self.last_text = text
        self.last_stats = {
            "audio_s": round(tr.seconds, 2),
            "mic_open_ms": round(d.meta.get("mic_open_ms", 0)),
            "transcribe_ms": round(tr.finish_s * 1000),
            "cleanup_ms": round(res.seconds * 1000),
            "cleanup": res.reason,
            "paste_ms": round((t_paste - (d.released_at or t_paste)) * 1000),
            "total_ms": round((done - d.released_at) * 1000) if d.released_at else 0,
            "app": exe,
            "title": title,
            "ended_by": d.why,
        }
        log.info(
            "dictated %.1fs into %s: mic open %dms%s, transcribe %dms, cleanup %dms (%s), text on screen %dms after release",
            tr.seconds, exe or "?", self.last_stats["mic_open_ms"], "" if d.meta.get("model_was_loaded", True) else " (model was cold)",
            self.last_stats["transcribe_ms"], self.last_stats["cleanup_ms"], res.reason, self.last_stats["paste_ms"],
        )
