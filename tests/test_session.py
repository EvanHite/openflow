"""The press/release rules, driven with a wav instead of a mic and a fake paste."""

import time

import pytest

from conftest import ROOT
from openflow import models, session
from openflow.asr import SpeechModel
from openflow.audio import FileRecorder
from openflow.cleanup import Cleaner
from openflow.config import Config
from openflow.overlay import NullOverlay
from openflow.tray import NullTray

pytestmark = pytest.mark.skipif(not models.is_downloaded(), reason="speech models not downloaded")

SHORT = ROOT / "tests/fixtures/audio/short.wav"


@pytest.fixture(scope="module")
def model():
    m = SpeechModel(Config().speech)
    m.get()
    return m


def make(model, monkeypatch, **kw):
    pasted = []
    monkeypatch.setattr(session.inject, "insert", lambda text, exe, cfg: pasted.append(text))
    cfg = Config()
    cfg.hotkey.max_seconds = kw.pop("max_seconds", 300)
    cleaner = Cleaner("", min_words=1000)  # no model: rule-based tidy only
    c = session.Controller(cfg, model, cleaner, NullOverlay(), NullTray(), lambda: FileRecorder(SHORT), **kw)
    c.pasted = pasted
    c.start()
    return c


@pytest.fixture
def ctl(model, monkeypatch):
    c = make(model, monkeypatch)
    yield c
    c.stop()


def hold(c, seconds, end="release"):
    c.done.clear()
    c.post("press")
    time.sleep(seconds)
    c.post(end)


def test_hold_pastes(ctl):
    hold(ctl, 1.6)
    assert ctl.done.wait(10)
    assert ctl.pasted and "Sounds good" in ctl.pasted[0]


def test_tap_does_nothing(ctl):
    hold(ctl, 0.1)
    time.sleep(1)
    assert ctl.pasted == []


@pytest.mark.parametrize("why", ["cancel", "combo"])
def test_cancel_drops(ctl, why):
    hold(ctl, 1.0, end=why)
    time.sleep(1)
    assert ctl.pasted == [] and ctl.current is None


def test_paused_ignores(ctl):
    ctl.paused = True
    hold(ctl, 1.0)
    time.sleep(0.5)
    assert ctl.pasted == [] and ctl.current is None


def test_time_cap_finishes_on_its_own(model, monkeypatch):
    c = make(model, monkeypatch, max_seconds=2)
    try:
        c.done.clear()
        c.post("press")
        assert c.done.wait(10), "cap did not end the recording"
        assert c.last_stats["ended_by"] == "time cap" and c.pasted
    finally:
        c.stop()


class SpyOverlay(NullOverlay):
    def __init__(self):
        self.calls = []

    def show(self, loading=False):
        self.calls.append("show")

    def show_error(self, text):
        self.calls.append("error")

    def hide(self):
        self.calls.append("hide")


class DeadMic:
    def start(self, sink, level=None):
        raise RuntimeError("device is gone")

    def stop(self):
        pass


def test_dead_mic_says_so_and_clears_on_release(model, monkeypatch):
    monkeypatch.setattr(session.inject, "insert", lambda *a: pytest.fail("nothing should paste"))
    ov = SpyOverlay()
    c = session.Controller(Config(), model, Cleaner("", min_words=1000), ov, NullTray(), DeadMic)
    c.start()
    try:
        hold(c, 0.5)
        time.sleep(0.3)
        assert ov.calls == ["show", "error", "hide"] and c.current is None
    finally:
        c.stop()


def test_watchdog_ends_a_stuck_recording(model, monkeypatch):
    held = {"now": True}
    c = make(model, monkeypatch, held_now=lambda: held["now"])
    try:
        c.done.clear()
        c.post("press")
        time.sleep(1.5)
        held["now"] = False  # key is up but the release event never came
        assert c.done.wait(10)
        assert c.last_stats["ended_by"] == "watchdog" and c.pasted
    finally:
        c.stop()
