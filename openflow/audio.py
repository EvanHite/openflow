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


class MicRecorder:
    def __init__(self, device_name: str = "") -> None:
        self.device_name = device_name
        self._stream = None

    def start(self, sink: Sink, level: Callable[[float], None] | None = None) -> None:
        import sounddevice as sd

        def callback(indata, frames, time_info, status) -> None:  # noqa: ARG001
            chunk = indata[:, 0].copy()
            sink(chunk)
            if level is not None:
                level(float(np.sqrt(np.mean(chunk * chunk))) if len(chunk) else 0.0)

        idx, extra = _pick_device(self.device_name)
        try:
            self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK, device=idx, extra_settings=extra, callback=callback)
        except Exception as exc:  # noqa: BLE001
            log.warning("WASAPI mic open failed (%s), trying the default driver", exc)
            self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK, callback=callback)
        self._stream.start()

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()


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
