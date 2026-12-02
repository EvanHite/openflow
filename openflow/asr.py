"""Speech to text while you hold the key.

Silero VAD watches the audio for pauses. Each stretch of speech between pauses is
transcribed once with Parakeet as soon as the pause arrives, and the stretch you are in
the middle of is re-transcribed every half second or so for the live overlay. On release,
short dictations get one clean pass over everything; long ones stitch the finished
stretches, so the wait after release stays short however long you talked.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from . import models
from .config import Speech

log = logging.getLogger(__name__)

RATE = 16000
FRAME = 512
CONTEXT = 64
PAD = int(0.25 * RATE)
ON, OFF = 0.5, 0.35


class SpeechModel:
    """Parakeet + Silero, loaded on first use and dropped from memory after a quiet spell."""

    def __init__(self, cfg: Speech) -> None:
        self.cfg = cfg
        self._asr = None
        self._vad = None
        self._lock = threading.RLock()
        self._timer: threading.Timer | None = None
        self.last_load_s = 0.0

    @property
    def loaded(self) -> bool:
        return self._asr is not None

    def _load(self) -> None:
        import onnxruntime as rt

        t0 = time.perf_counter()
        self._asr = models.load_asr("int8", self.cfg.device, self.cfg.threads)
        opts = rt.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        self._vad = rt.InferenceSession(str(models.vad_model_path()), sess_options=opts, providers=["CPUExecutionProvider"])
        self.last_load_s = time.perf_counter() - t0

    def get(self):
        with self._lock:
            if self._asr is None:
                self._load()
            return self._asr, self._vad

    def preload(self) -> None:
        if not self.loaded:
            threading.Thread(target=self.get, name="speech-load", daemon=True).start()

    def touch(self) -> None:
        """Restart the idle countdown."""
        if self._timer:
            self._timer.cancel()
        if self.cfg.unload_after_min > 0:
            self._timer = threading.Timer(self.cfg.unload_after_min * 60, self.unload)
            self._timer.daemon = True
            self._timer.start()

    def unload(self) -> None:
        with self._lock:
            if self._asr is not None:
                self._asr = None
                self._vad = None
                import gc

                gc.collect()
                log.info("speech model unloaded after %.0f idle minutes", self.cfg.unload_after_min)


@dataclass
class Transcript:
    text: str
    audio: np.ndarray
    seconds: float
    finish_s: float
    heard_speech: bool


class StreamingTranscriber:
    def __init__(self, model: SpeechModel, cfg: Speech, on_update: Callable[[str], None] | None = None) -> None:
        self.model = model
        self.cfg = cfg
        self.on_update = on_update
        self._q: queue.Queue[np.ndarray | None] = queue.Queue()
        self._chunks: list[np.ndarray] = []
        self._n = 0  # samples received
        self._pending = np.zeros(0, dtype=np.float32)
        self._ctx = np.zeros(CONTEXT, dtype=np.float32)
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._vad_pos = 0  # samples run through VAD
        self._seg_start: int | None = None
        self._last_speech = 0
        self._probs: list[tuple[int, float]] = []
        self._first_speech: int | None = None
        self._committed: list[str] = []
        self._committed_until = 0
        self._partial = ""
        self._last_partial_t = 0.0
        self._partial_interval = 0.5
        self._done = threading.Event()
        self._result: Transcript | None = None
        self._release_t = 0.0
        self._aborted = False
        self._thread = threading.Thread(target=self._run, name="transcriber", daemon=True)
        self._thread.start()

    # -- called from the audio thread ------------------------------------------------------

    def feed(self, chunk: np.ndarray) -> None:
        self._q.put(chunk)

    # -- called from the session -----------------------------------------------------------

    def finish(self, timeout: float = 30.0) -> Transcript:
        self._release_t = time.perf_counter()
        self._q.put(None)
        self._done.wait(timeout)
        if self._result is None:
            raise TimeoutError("transcriber did not finish")
        return self._result

    def abort(self) -> None:
        self._aborted = True
        self._q.put(None)

    # -- worker ----------------------------------------------------------------------------

    def _audio(self, start: int, end: int) -> np.ndarray:
        if not self._chunks:
            return np.zeros(0, dtype=np.float32)
        if len(self._chunks) > 1:
            self._chunks = [np.concatenate(self._chunks)]
        return self._chunks[0][max(0, start) : max(0, end)]

    def _run(self) -> None:
        try:
            asr, vad = self.model.get()
            while True:
                chunk = self._q.get()
                if chunk is None:
                    break
                self._take(chunk)
                while not self._q.empty():
                    nxt = self._q.get()
                    if nxt is None:
                        self._finish(asr)
                        return
                    self._take(nxt)
                self._run_vad(vad, asr)
                if self.cfg.live_preview:
                    self._maybe_partial(asr)
            self._finish(asr)
        except Exception:  # noqa: BLE001
            log.exception("transcriber crashed")
            self._result = Transcript("", self._audio(0, self._n), self._n / RATE, 0.0, False)
            self._done.set()

    def _take(self, chunk: np.ndarray) -> None:
        self._chunks.append(chunk.astype(np.float32, copy=False))
        self._pending = np.concatenate([self._pending, chunk])
        self._n += len(chunk)

    def _run_vad(self, vad, asr) -> None:
        while len(self._pending) >= FRAME:
            frame, self._pending = self._pending[:FRAME], self._pending[FRAME:]
            x = np.concatenate([self._ctx, frame])[None, :]
            out, self._state = vad.run(["output", "stateN"], {"input": x, "state": self._state, "sr": np.array(RATE, dtype=np.int64)})
            self._ctx = frame[-CONTEXT:]
            p = float(out[0, 0])
            pos = self._vad_pos
            self._vad_pos += FRAME
            if self._seg_start is None:
                if p >= ON:
                    self._seg_start = pos
                    self._last_speech = pos + FRAME
                    self._probs = []
                    if self._first_speech is None:
                        self._first_speech = pos
                continue
            self._probs.append((pos, p))
            if p >= OFF:
                self._last_speech = pos + FRAME
            elif pos - self._last_speech >= self.cfg.pause_ms * RATE / 1000:
                self._commit(asr, self._last_speech)
            elif pos - self._seg_start >= self.cfg.max_segment_s * RATE:
                # very long run with no pause: cut at the quietest moment of the last 3 s
                recent = [(i, q) for i, q in self._probs if i >= pos - 3 * RATE]
                cut = min(recent, key=lambda t: t[1])[0] if recent else pos
                self._commit(asr, cut, padded=False)
                self._seg_start = cut
                self._probs = [(i, q) for i, q in self._probs if i >= cut]

    def _commit(self, asr, end: int, padded: bool = True) -> None:
        assert self._seg_start is not None
        start = max(self._committed_until, self._seg_start - PAD)
        stop = min(self._n, end + PAD) if padded else end
        text = asr.recognize(self._audio(start, stop)).strip()
        if text:
            self._committed.append(text)
        self._committed_until = stop
        self._seg_start = None
        self._partial = ""
        self._emit()

    def _maybe_partial(self, asr) -> None:
        if self._seg_start is None or not self._q.empty():
            return
        now = time.perf_counter()
        if now - self._last_partial_t < self._partial_interval:
            return
        start = max(self._committed_until, self._seg_start - PAD)
        if self._n - start < RATE // 2:
            return
        t0 = time.perf_counter()
        self._partial = asr.recognize(self._audio(start, self._n)).strip()
        cost = time.perf_counter() - t0
        self._last_partial_t = time.perf_counter()
        self._partial_interval = max(0.5, cost * 1.5)
        self._emit()

    def _emit(self) -> None:
        if self.on_update:
            self.on_update(" ".join([*self._committed, self._partial]).strip())

    def _finish(self, asr) -> None:
        if self._aborted:
            self._result = Transcript("", np.zeros(0, dtype=np.float32), self._n / RATE, 0.0, False)
            self._done.set()
            return
        # flush VAD over whatever is left: a backlog of whole frames (if the model was still
        # loading) plus the last partial frame, padded with silence
        _, vad = self.model.get()
        tail = len(self._pending) % FRAME
        if tail:
            self._pending = np.concatenate([self._pending, np.zeros(FRAME - tail, dtype=np.float32)])
        self._run_vad(vad, asr)
        seconds = self._n / RATE
        heard = self._first_speech is not None
        if seconds <= self.cfg.full_pass_max_s or not self._committed:
            if heard:
                start = max(0, self._first_speech - PAD)
                end = min(self._n, self._last_speech + PAD)
                text = asr.recognize(self._audio(start, end)).strip()
            elif seconds > 0.4:
                # VAD heard nothing; give Parakeet one look in case it was quiet speech
                text = asr.recognize(self._audio(0, self._n)).strip()
            else:
                text = ""
        else:
            if self._seg_start is not None:
                self._commit(asr, self._last_speech)
            text = " ".join(self._committed)
        finish_s = time.perf_counter() - self._release_t if self._release_t else 0.0
        self._result = Transcript(text, self._audio(0, self._n), seconds, finish_s, heard)
        self._done.set()
