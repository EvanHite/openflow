"""Times Parakeet on the fixture audio: load time, real-time factor, and the text it hears."""

import argparse
import json
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from openflow import models  # noqa: E402


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return data.astype(np.float32) / 32768.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--quant", default="int8")
    args = ap.parse_args()

    t0 = time.perf_counter()
    asr = models.load_asr(args.quant, args.device, args.threads)
    print(f"load {time.perf_counter() - t0:.2f}s")
    asr.recognize(np.zeros(16000, dtype=np.float32))  # warm-up

    expected = {}
    for line in (ROOT / "tests/fixtures/speech.jsonl").read_text().splitlines():
        if line.strip():
            item = json.loads(line)
            expected[item["id"]] = item["text"]

    total_audio = total_time = 0.0
    for wav in sorted((ROOT / "tests/fixtures/audio").glob("*.wav")):
        audio = read_wav(wav)
        secs = len(audio) / 16000
        t = time.perf_counter()
        text = asr.recognize(audio)
        dt = time.perf_counter() - t
        total_audio += secs
        total_time += dt
        print(f"{wav.stem:11s} {secs:5.1f}s audio  {dt * 1000:6.0f}ms  x{secs / dt:5.1f}  | {text}")
    print(f"overall x{total_audio / total_time:.1f} real time")


if __name__ == "__main__":
    main()
