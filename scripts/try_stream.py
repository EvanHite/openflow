"""Feeds fixture wavs through the streaming transcriber in real time and prints what it shows."""

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from openflow.asr import SpeechModel, StreamingTranscriber  # noqa: E402
from openflow.audio import FileRecorder  # noqa: E402
from openflow.config import Speech  # noqa: E402

speed = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
names = sys.argv[2:] or ["list", "long", "short"]
model = SpeechModel(Speech())
model.get()
for name in names:
    rec = FileRecorder(ROOT / f"tests/fixtures/audio/{name}.wav", speed=speed)
    updates = []
    t0 = time.perf_counter()
    tr = StreamingTranscriber(model, Speech(), lambda s: updates.append((time.perf_counter() - t0, s)))
    rec.start(tr.feed)
    time.sleep(rec.seconds / speed + 0.3)
    rec.stop()
    res = tr.finish()
    print(f"\n[{name}] {res.seconds:.1f}s audio, {len(updates)} live updates, finish {res.finish_s * 1000:.0f}ms")
    for t, s in updates[:: max(1, len(updates) // 6)]:
        print(f"  {t:5.1f}s | {s[-90:]}")
    print(f"  FINAL | {res.text}")
