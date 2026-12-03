"""Entry point: python -m openflow (pythonw.exe when started at login)."""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
# numpy only does light work here; one math thread saves ~350 MB of reserved buffers.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from . import __version__, config, models, paths, win32  # noqa: E402

log = logging.getLogger("openflow")


def setup_logging(level: str, console: bool) -> None:
    paths.LOG_DIR.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [RotatingFileHandler(paths.LOG_DIR / "openflow.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")]
    if console and (sys.stdout is not None or sys.stderr is not None):
        handlers.append(logging.StreamHandler(sys.stdout if sys.stdout is not None else sys.stderr))
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO), format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)
    for noisy in ("httpx", "httpx2", "huggingface_hub", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="openflow", description="Hold a key, talk, and clean text lands where your cursor is.")
    ap.add_argument("--console", action="store_true", help="also log to the terminal")
    ap.add_argument("--download", action="store_true", help="download the speech models and exit")
    ap.add_argument("--simulate", type=Path, metavar="WAV", help="run one dictation from a 16 kHz wav file, paste it, and exit")
    ap.add_argument("--audio-file", type=Path, metavar="WAV", help="use a wav file instead of the microphone for every press (testing)")
    ap.add_argument("--no-tray", action="store_true")
    ap.add_argument("--no-overlay", action="store_true")
    ap.add_argument("--supervise", action="store_true", help="run OpenFlow and start it again if it crashes (used at sign-in)")
    ap.add_argument("--set", action="append", metavar="SECTION.KEY=VALUE", help="change a setting in config.toml and exit, e.g. --set cleanup.enabled=true")
    ap.add_argument("--version", action="version", version=f"OpenFlow {__version__}")
    return ap.parse_args(argv)


RESTART_CODE = 3
MAX_CRASHES = 5
CRASH_WINDOW_S = 600


def supervise(argv: list[str]) -> int:
    """Keeps one OpenFlow running. Quit from the tray (exit 0) ends it; a crash restarts it,
    up to 5 times in 10 minutes. Waiting on the child costs no CPU."""
    child_args = [a for a in argv if a != "--supervise"]
    crashes: list[float] = []
    env = dict(os.environ, OPENFLOW_SUPERVISED="1")
    while True:
        child = subprocess.Popen([sys.executable, "-m", "openflow", *child_args], cwd=str(paths.REPO_DIR), env=env)  # noqa: S603
        code = child.wait()
        if code == 0:
            log.info("supervisor: OpenFlow quit, stopping")
            return 0
        if code == RESTART_CODE:
            continue
        now = time.monotonic()
        crashes = [t for t in crashes if now - t < CRASH_WINDOW_S] + [now]
        if len(crashes) >= MAX_CRASHES:
            log.error("supervisor: OpenFlow crashed %d times in %d minutes, giving up", len(crashes), CRASH_WINDOW_S // 60)
            return 1
        log.warning("supervisor: OpenFlow exited with code %s, starting it again in 3 s", code)
        time.sleep(3)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    paths.ensure_dirs()
    config.ensure_user_files()
    cfg = config.load()
    setup_logging(cfg.debug.log_level, args.console or args.download or bool(args.simulate))

    if args.set:
        for item in args.set:
            key, _, value = item.partition("=")
            config.set_value(key.strip(), value.strip())
            print(f"set {key.strip()} = {value.strip()} in {paths.CONFIG_FILE}")
        return 0

    if args.download:
        log.info("downloading speech models to %s", paths.MODELS_DIR)
        models.download("int8")
        log.info("done")
        return 0

    if args.supervise:
        return supervise(argv if argv is not None else sys.argv[1:])

    mutex = win32.single_instance()
    if mutex is None:
        log.info("OpenFlow is already running")
        return 0
    win32.make_dpi_aware()

    if not models.is_downloaded("int8"):
        log.info("speech models missing, downloading (about 650 MB)")
        models.download("int8")
    os.environ["HF_HUB_OFFLINE"] = "1"

    from .asr import SpeechModel
    from .audio import FileRecorder, MicRecorder, devices_changed
    from .cleanup import Cleaner
    from .dictionary import Dictionary
    from .hotkey import HotkeyHook
    from .overlay import NullOverlay, Overlay
    from .session import Controller
    from .tray import NullTray, Tray

    c = cfg.cleanup
    cleaner = Cleaner(
        c.model, host=c.host, style=c.style, timeout=c.timeout_s, keep_alive=c.keep_alive,
        min_words=c.min_words, max_drift=c.max_drift, dictionary=Dictionary.load(paths.DICTIONARY_FILE), s1_styling=c.styling,
    )
    model = SpeechModel(cfg.speech)
    overlay = NullOverlay() if args.no_overlay or not cfg.overlay.enabled else Overlay()
    overlay.start()
    audio_file = args.simulate or args.audio_file
    warm_up(model, cleaner, cfg, mic=not audio_file)

    recorder_factory = (lambda: FileRecorder(audio_file)) if audio_file else (lambda: MicRecorder(cfg.audio.device))
    if not audio_file and isinstance(overlay, Overlay):
        overlay.on_devices_changed = devices_changed

    quit_event = threading.Event()
    restart = {"wanted": False}
    fatal = threading.Event()

    def on_thread_error(err: threading.ExceptHookArgs) -> None:
        name = err.thread.name if err.thread else "?"
        log.error("thread %s crashed", name, exc_info=(err.exc_type, err.exc_value, err.exc_traceback))
        if name in ("hotkey", "controller", "finisher"):
            # Exit with an error so Task Scheduler starts a fresh copy.
            fatal.set()
            quit_event.set()

    threading.excepthook = on_thread_error

    hook = None
    if not args.simulate:
        hook = HotkeyHook(cfg.hotkey.key, cfg.hotkey.cancel_key, lambda e: ctl.post(e))

    tray = NullTray()
    ctl = Controller(
        cfg, model, cleaner, overlay, tray, recorder_factory,
        held_now=hook.all_held_now if hook else None,
        on_watchdog=hook.reset if hook else None,
    )
    if not args.no_tray and not args.simulate:
        def on_pause(p: bool) -> None:
            ctl.set_paused(p)
            if hook:
                hook.paused = p

        def on_restart() -> None:
            restart["wanted"] = True
            quit_event.set()

        tray = Tray(on_pause, on_restart, quit_event.set)
        ctl.tray = tray
        tray.start()
    ctl.start()

    if args.simulate:
        return simulate(ctl, args.simulate)

    hook.start()
    log.info("OpenFlow %s running (hold %s to talk)", __version__, cfg.hotkey.key)
    try:
        while not quit_event.wait(1.0):
            pass
    except KeyboardInterrupt:
        pass
    log.info("shutting down")
    hook.stop()
    ctl.stop()
    tray.stop()
    overlay.stop()
    if restart["wanted"]:
        if os.environ.get("OPENFLOW_SUPERVISED"):
            return RESTART_CODE
        win32.kernel32.CloseHandle(mutex)
        subprocess.Popen([sys.executable, "-m", "openflow", *(argv if argv is not None else sys.argv[1:])], cwd=str(paths.REPO_DIR))  # noqa: S603
    return 1 if fatal.is_set() else 0


def warm_up(model, cleaner, cfg, mic: bool = True) -> None:
    """Load everything a press needs now, in the background, so the first press is instant:
    the speech model, the mic driver, and the cleanup model in Ollama."""

    def run() -> None:
        t0 = time.perf_counter()
        try:
            if mic:
                from .audio import warm

                warm(cfg.audio.device)
        except Exception as exc:  # noqa: BLE001
            log.warning("microphone warm-up failed: %s", exc)
        try:
            model.get()
            import numpy as np

            asr, _ = model.get()
            asr.recognize(np.zeros(8000, dtype=np.float32))  # first inference allocates buffers
        except Exception:  # noqa: BLE001
            log.exception("speech model warm-up failed")
        if cfg.cleanup.enabled:
            cleaner.warm()
        log.info("warm and ready in %.1fs", time.perf_counter() - t0)

    threading.Thread(target=run, name="warm-up", daemon=True).start()


def simulate(ctl, wav: Path) -> int:
    from .audio import read_wav

    seconds = len(read_wav(wav)) / 16000
    log.info("simulating a %.1fs dictation from %s", seconds, wav)
    ctl.model.get()
    ctl.done.clear()
    ctl.post("press")
    time.sleep(seconds + 0.4)
    ctl.post("release")
    ctl.done.wait(60)
    log.info("result: %r", ctl.last_text)
    log.info("stats: %s", ctl.last_stats)
    ctl.stop()
    time.sleep(0.2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
