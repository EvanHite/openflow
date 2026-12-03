"""Opening the mic survives a stale device list, like a USB mic that dropped off during sleep."""

import sys
import types

import pytest

from openflow import audio


class FakeStream:
    fail_starts = 0
    made: list = []

    def __init__(self, **kw):
        self.kw = kw
        self.closed = False
        FakeStream.made.append(self)

    def start(self):
        if FakeStream.fail_starts > 0:
            FakeStream.fail_starts -= 1
            raise RuntimeError("Error starting stream: device is gone")

    def stop(self):
        pass

    def close(self, ignore_errors=True):  # noqa: ARG002
        self.closed = True


@pytest.fixture
def rereads(monkeypatch):
    count = {"n": 0}
    sd = types.SimpleNamespace(
        query_hostapis=lambda: [{"name": "Windows WASAPI", "default_input_device": 2}],
        query_devices=lambda: [{"name": "mic", "max_input_channels": 1, "hostapi": 0}] * 3,
        WasapiSettings=lambda auto_convert: {"auto_convert": auto_convert},
        InputStream=FakeStream,
        _terminate=lambda: count.__setitem__("n", count["n"] + 1),
        _initialize=lambda: None,
    )
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    monkeypatch.setattr(audio, "_open_streams", 0)
    FakeStream.fail_starts, FakeStream.made = 0, []
    return count


def test_rereads_devices_and_retries(rereads):
    FakeStream.fail_starts = 1
    r = audio.MicRecorder()
    r.start(lambda chunk: None)
    assert rereads["n"] == 1
    assert FakeStream.made[0].closed and not FakeStream.made[1].closed
    assert FakeStream.made[1].kw["device"] == 2
    r.stop()
    assert audio._open_streams == 0


def test_falls_back_to_default_driver(rereads):
    FakeStream.fail_starts = 2
    r = audio.MicRecorder()
    r.start(lambda chunk: None)
    assert FakeStream.made[-1].kw["device"] is None
    r.stop()


def test_gives_up_without_leaking_a_stream(rereads):
    FakeStream.fail_starts = 3
    r = audio.MicRecorder()
    with pytest.raises(RuntimeError):
        r.start(lambda chunk: None)
    assert all(s.closed for s in FakeStream.made)
    assert audio._open_streams == 0


def test_never_rereads_during_a_recording(rereads):
    r = audio.MicRecorder()
    r.start(lambda chunk: None)
    assert audio.refresh_devices() is False and rereads["n"] == 0
    r.stop()
    assert audio.refresh_devices() is True and rereads["n"] == 1
