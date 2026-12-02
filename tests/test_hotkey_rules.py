import pytest

from openflow import hotkey
from openflow.win32 import VK


@pytest.fixture
def hook(monkeypatch):
    monkeypatch.setattr(hotkey.win32, "send_keys", lambda *a, **k: 0)
    events = []
    h = hotkey.HotkeyHook("right_ctrl", "esc", events.append)
    h.events = events
    return h


def test_press_and_release(hook):
    rc = VK["right_ctrl"]
    hook._handle(rc, True)
    hook._handle(rc, True)  # auto-repeat
    hook._handle(rc, False)
    assert hook.events == ["press", "release"]


def test_esc_cancels_and_is_swallowed(hook):
    rc, esc = VK["right_ctrl"], VK["esc"]
    hook._handle(rc, True)
    assert hook._handle(esc, True) is True
    assert hook._handle(esc, False) is True
    hook._handle(rc, False)
    assert hook.events == ["press", "cancel"]


def test_other_key_is_a_shortcut_not_dictation(hook):
    rc = VK["right_ctrl"]
    hook._handle(rc, True)
    assert hook._handle(ord("C"), True) is False  # Right Ctrl+C still reaches the app
    hook._handle(rc, False)
    assert hook.events == ["press", "combo"]


def test_esc_alone_passes_through(hook):
    assert hook._handle(VK["esc"], True) is False
    assert hook.events == []


def test_paused_ignores_presses(hook):
    hook.paused = True
    hook._handle(VK["right_ctrl"], True)
    assert hook.events == []


def test_combo_hotkey(monkeypatch):
    sent = []
    monkeypatch.setattr(hotkey.win32, "send_keys", lambda ev, **k: sent.append(ev))
    events = []
    h = hotkey.HotkeyHook("left_ctrl+left_win", "esc", events.append)
    h._handle(VK["left_ctrl"], True)
    assert events == []
    h._handle(VK["left_win"], True)
    assert events == ["press"] and sent  # Start-menu mask tapped
    h._handle(VK["left_ctrl"], False)
    assert events == ["press", "release"]


def test_unknown_key_name():
    with pytest.raises(ValueError):
        hotkey.parse_keys("hyper")
