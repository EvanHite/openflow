"""End-to-end checks through the real keyboard hook, with a wav standing in for the mic.

Starts OpenFlow, opens a throwaway text window, injects Right Ctrl presses the way a
keyboard would, and reads back what landed. Run: python tests/e2e_hotkey.py

It presses real keys, so run it only when nobody is using the keyboard, and quit any
installed OpenFlow first (scripts/uninstall.ps1 or Quit in the tray).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from openflow import win32  # noqa: E402

PY = sys.executable
RCTRL, ESC, KEY_A = 0xA3, 0x1B, 0x41
TMP = Path(tempfile.mkdtemp(prefix="openflow-e2e-"))


def start_openflow(wav: str, max_seconds: int = 300) -> subprocess.Popen:
    cfg = TMP / "config.toml"
    cfg.write_text(f"[hotkey]\nmax_seconds = {max_seconds}\n", encoding="utf-8")
    log = TMP / "openflow.out"
    env = dict(os.environ, OPENFLOW_CONFIG=str(cfg))
    proc = subprocess.Popen(
        [PY, "-m", "openflow", "--audio-file", str(ROOT / "tests/fixtures/audio" / wav), "--no-tray", "--console"],
        cwd=ROOT, env=env, stdout=log.open("w"), stderr=subprocess.STDOUT,
    )
    for _ in range(100):
        if "running" in log.read_text(errors="ignore"):
            return proc
        time.sleep(0.1)
    raise RuntimeError("OpenFlow did not start:\n" + log.read_text(errors="ignore"))


def target(seconds: float) -> tuple[subprocess.Popen, Path]:
    out = TMP / f"target-{time.time_ns()}.txt"
    proc = subprocess.Popen([PY, str(ROOT / "tests/paste_target.py"), str(out), str(seconds)])
    time.sleep(1.2)
    return proc, out


def key(vk: int, up: bool, tag: bool = False) -> None:
    if vk == RCTRL and up and not tag and win32.foreground_app()[1] != "OpenFlow paste target":
        # Focus moved off the test window: cancel instead of pasting into someone's app.
        win32.send_keys([(ESC, False), (ESC, True)], tag=False)
        print("     (test window lost focus, dictation cancelled)")
    win32.send_keys([(vk, up)], tag=tag)


def run_case(name: str, wav: str, actions, expect_text: bool, max_seconds: int = 300, life: float = 12) -> bool:
    of = start_openflow(wav, max_seconds)
    try:
        tproc, out = target(life)
        actions()
        tproc.wait(30)
        got = out.read_text(encoding="utf-8") if out.exists() else ""
    finally:
        of.terminate()
        of.wait(10)
    ok = bool(got.strip()) == expect_text
    print(f"{'ok  ' if ok else 'FAIL'} {name:34s} -> {got.strip()[:70]!r}")
    if not ok:
        print((TMP / "openflow.out").read_text(errors="ignore")[-1500:])
    return ok


def hold(seconds: float) -> None:
    key(RCTRL, False)
    time.sleep(seconds)
    key(RCTRL, True)


def esc_cancel() -> None:
    key(RCTRL, False)
    time.sleep(1.5)
    key(ESC, False)
    key(ESC, True)
    time.sleep(0.3)
    key(RCTRL, True)


def combo_cancel() -> None:
    key(RCTRL, False)
    time.sleep(1.0)
    key(KEY_A, False)
    key(KEY_A, True)
    time.sleep(0.3)
    key(RCTRL, True)


def missed_release() -> None:
    key(RCTRL, False)
    time.sleep(3.2)
    key(RCTRL, True, tag=True)  # the hook never sees this release; the watchdog must notice


def stuck_past_cap() -> None:
    key(RCTRL, False)
    time.sleep(4.5)  # cap is 2 s in this case
    key(RCTRL, True)


if __name__ == "__main__":
    results = [
        run_case("hold and release pastes", "short.wav", lambda: hold(3.2), True),
        run_case("quick tap does nothing", "short.wav", lambda: hold(0.1), False),
        run_case("Esc while holding cancels", "short.wav", esc_cancel, False),
        run_case("shortcut while holding cancels", "short.wav", combo_cancel, False),
        run_case("missed release: watchdog pastes", "short.wav", missed_release, True),
        run_case("time cap stops and pastes", "list.wav", stuck_past_cap, True, max_seconds=2),
    ]
    print(f"\n{sum(results)}/{len(results)} passed")
    sys.exit(0 if all(results) else 1)
