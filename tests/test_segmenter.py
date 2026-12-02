"""Streams the fixture audio (4x real time) and checks the stitched transcript."""

import json
import re
import time

import numpy as np
import pytest

from conftest import ROOT
from openflow import models
from openflow.asr import SpeechModel, StreamingTranscriber
from openflow.audio import FileRecorder
from openflow.config import Speech

pytestmark = pytest.mark.skipif(not models.is_downloaded(), reason="speech models not downloaded")

# "heard" is what a correct transcript looks like when it differs from the spoken script
EXPECTED = {
    item["id"]: item.get("heard", item["text"])
    for item in (json.loads(line) for line in (ROOT / "tests/fixtures/speech.jsonl").read_text().splitlines() if line.strip())
}


def words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", s.lower())


def wer(ref: str, hyp: str) -> float:
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, d[0] = d[0], i
        for j, hw in enumerate(h, 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (rw != hw))
            prev, d[j] = d[j], cur
    return d[len(h)] / max(1, len(r))


@pytest.fixture(scope="module")
def model():
    m = SpeechModel(Speech())
    m.get()
    return m


@pytest.mark.parametrize("name", sorted(EXPECTED))
@pytest.mark.parametrize("full_pass", [60, 0], ids=["full-pass", "stitched"])
def test_stream(model, name, full_pass):
    cfg = Speech(full_pass_max_s=full_pass)
    updates = []
    rec = FileRecorder(ROOT / f"tests/fixtures/audio/{name}.wav", speed=4)
    tr = StreamingTranscriber(model, cfg, updates.append)
    rec.start(tr.feed)
    time.sleep(rec.seconds / 4 + 0.2)
    rec.stop()
    res = tr.finish()
    assert res.heard_speech
    assert wer(EXPECTED[name], res.text) < 0.08, res.text
    assert updates, "no live updates"


def test_silence_gives_nothing(model):
    tr = StreamingTranscriber(model, Speech())
    for _ in range(40):
        tr.feed(np.zeros(512, dtype=np.float32))
    res = tr.finish()
    assert res.text == "" and not res.heard_speech


def test_abort(model):
    tr = StreamingTranscriber(model, Speech())
    tr.feed(np.zeros(512, dtype=np.float32))
    tr.abort()
    assert tr._done.wait(5)
    assert tr._result.text == ""
