"""Microphone capture. The stream exists only between key press and release."""

from __future__ import annotations

import logging
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

RATE = 16000
BLOCK = 512  # 32 ms

Sink = Callable[[np.ndarray], None]


def _pick_device(name: str):
    """Returns (device index or None, extra_settings) preferring WASAPI with resampling on."""
    import sounddevice as sd

    hostapis = sd.query_hostapis()
    wasapi = next((i for i, h in enumerate(hostapis) if "WASAPI" in h["name"]), None)
    devices = sd.query_devices()
    if name:
        matches = [i for i, d in enumerate(devices) if d["max_input_channels"] > 0 and name.lower() in d["name"].lower()]
        matches.sort(key=lambda i: devices[i]["hostapi"] != wasapi)
        if matches:
            idx = matches[0]
            extra = sd.WasapiSettings(auto_convert=True) if devices[idx]["hostapi"] == wasapi else None
            return idx, extra
        log.warning("no microphone matching %r, using the Windows default", name)
    if wasapi is not None:
        idx = hostapis[wasapi]["default_input_device"]
        if idx is not None and idx >= 0:
            return idx, sd.WasapiSettings(auto_convert=True)
    return None, None


# PortAudio reads the device list once. A USB mic that is unplugged, or drops off during sleep,
# keeps a dead entry until the list is read again, so every press would fail to open it.
_devices_lock = threading.RLock()
_open_streams = 0
_refresh_timer: threading.Timer | None = None
REFRESH_DELAY_S = 1.5


def refresh_devices() -> bool:
    """Read the device list again (about 90 ms). Skipped while a recording is open, because
    it would close that stream. Returns True if it ran."""
    import sounddevice as sd

    with _devices_lock:
        if _open_streams:
            return False
        t0 = time.perf_counter()
        sd._terminate()  # noqa: SLF001
        sd._initialize()  # noqa: SLF001
        log.info("audio devices re-read in %.0f ms", (time.perf_counter() - t0) * 1000)
        return True


def devices_changed() -> None:
    """Windows reported a device change or a wake from sleep. Re-read the list once things
    settle, off the key press path, so the next press opens the mic that exists now."""
    global _refresh_timer

    def run() -> None:
        try:
            if not refresh_devices():
                devices_changed()  # recording right now: try again after it ends
        except Exception:  # noqa: BLE001
            log.exception("could not re-read the audio devices")

    with _devices_lock:
        if _refresh_timer is not None:
            _refresh_timer.cancel()
        _refresh_timer = threading.Timer(REFRESH_DELAY_S, run)
        _refresh_timer.daemon = True
        _refresh_timer.start()


def warm(device_name: str = "") -> None:
    """The first mic open in a process costs 100 to 900 ms on Windows; later ones take under
    10 ms. Pay it at startup instead of clipping the first word of the first press. The stream
    is created and closed without being started, so nothing is recorded."""
    import sounddevice as sd

    with _devices_lock:
        idx, extra = _pick_device(device_name)
        stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK, device=idx, extra_settings=extra, callback=lambda *a: None)
        stream.close()


class MicRecorder:
    def __init__(self, device_name: str = "") -> None:
        self.device_name = device_name
        self._stream = None

    def start(self, sink: Sink, level: Callable[[float], None] | None = None) -> None:
        global _open_streams

        def callback(indata, frames, time_info, status) -> None:  # noqa: ARG001
            chunk = indata[:, 0].copy()
            sink(chunk)
            if level is not None:
                level(float(np.sqrt(np.mean(chunk * chunk))) if len(chunk) else 0.0)

        with _devices_lock:
            try:
                self._open(callback, wasapi=True)
            except Exception as exc:  # noqa: BLE001
                log.warning("microphone did not open (%s), re-reading the device list", exc)
                self._close()
                refresh_devices()
                try:
                    self._open(callback, wasapi=True)
                except Exception as exc2:  # noqa: BLE001
                    log.warning("WASAPI microphone still did not open (%s), trying the default driver", exc2)
                    self._close()
                    try:
                        self._open(callback, wasapi=False)
                    except Exception:
                        self._close()
                        raise
            _open_streams += 1

    def _open(self, callback, wasapi: bool) -> None:
        import sounddevice as sd

        idx, extra = _pick_device(self.device_name) if wasapi else (None, None)
        self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK, device=idx, extra_settings=extra, callback=callback)
        self._stream.start()

    def _close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.close(ignore_errors=True)
            except Exception:  # noqa: BLE001
                pass

    def stop(self) -> None:
        global _open_streams
        stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.stop()
        finally:
            stream.close()
            with _devices_lock:
                _open_streams = max(0, _open_streams - 1)


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        if w.getframerate() != RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{path} must be 16 kHz mono 16-bit PCM")
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return data.astype(np.float32) / 32768.0


def write_wav(path: Path, audio: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())


class FileRecorder:
    """Plays a wav into the pipeline at real-time speed, standing in for the mic in tests."""

    def __init__(self, path: Path, speed: float = 1.0) -> None:
        self.audio = read_wav(path)
        self.speed = speed
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, sink: Sink, level: Callable[[float], None] | None = None) -> None:
        self._stop.clear()

        def run() -> None:
            step = BLOCK / RATE / self.speed
            next_t = time.perf_counter()
            for i in range(0, len(self.audio), BLOCK):
                if self._stop.is_set():
                    return
                chunk = self.audio[i : i + BLOCK]
                sink(chunk)
                if level is not None:
                    level(float(np.sqrt(np.mean(chunk * chunk))))
                next_t += step
                time.sleep(max(0.0, next_t - time.perf_counter()))
            # keep feeding silence until released, like a mic would
            while not self._stop.wait(step):
                sink(np.zeros(BLOCK, dtype=np.float32))

        self._thread = threading.Thread(target=run, name="file-audio", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(1)

    @property
    def seconds(self) -> float:
        return len(self.audio) / RATE
