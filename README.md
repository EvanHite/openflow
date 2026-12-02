# OpenFlow

Hold a key, talk, let go. Clean text lands wherever your cursor is.

OpenFlow is a free, local voice dictation app for Windows, in the spirit of tools like Wispr Flow. It runs entirely on your own machine: no account, no word limit, and nothing you say leaves your computer.

- **Hold Right Ctrl and talk.** Your words show up live in a small bar at the bottom of the screen.
- **Let go.** OpenFlow drops the ums, applies your corrections ("Tuesday, no wait, Wednesday" becomes "Wednesday"), writes numbers as digits, turns spoken lists into real lists, and pastes the result into the app you're in.
- **Fast.** Text is usually on screen 0.1 to 0.3 seconds after you let go.
- **Light.** About 90 MB of RAM and no CPU or GPU while you aren't talking.

## How it works

1. The microphone opens when you press the key and closes when you let go.
2. Silero VAD splits your speech at pauses, and NVIDIA Parakeet TDT 0.6B v3 transcribes each piece on the CPU, about 25 to 30 times faster than real time on a 6-core desktop chip. The piece you're in the middle of is re-read every half second for the live bar.
3. When you let go, S1-mini, a small model built for cleaning up transcripts, tidies the text through Ollama in about a tenth of a second.
4. The text is pasted with Ctrl+V, and your clipboard is put back the way it was.

## Requirements

- Windows 10 or 11
- Python 3.11, 3.12 or 3.13 ([python.org](https://www.python.org/downloads/), tick "Add python.exe to PATH")
- [Ollama](https://ollama.com/download) for the cleanup step (optional: without it you get the raw transcript)
- About 1.2 GB of disk: 650 MB speech model, 500 MB cleanup model
- Any recent CPU. A GPU is optional and only used by Ollama.

## Install

```powershell
git clone https://github.com/EvanHite/openflow.git
cd openflow
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

The installer:

1. creates a Python environment in `.venv` and installs the dependencies
2. downloads the speech models to `%LOCALAPPDATA%\OpenFlow\models`
3. pulls the cleanup model into Ollama
4. copies the default settings and word list to `%APPDATA%\OpenFlow`
5. registers a Task Scheduler task so OpenFlow starts every time you sign in, and starts it now

When it's done, there's a bars icon in the system tray. Hold Right Ctrl and talk.

Windows doesn't let normal apps paste into windows running as administrator. If you want OpenFlow to work there too, run the installer from an administrator PowerShell with `-Elevated`.

## Use

| Do this | What happens |
| --- | --- |
| Hold Right Ctrl and talk | Your words appear live in the bar |
| Let go | Cleaned text is pasted where your cursor is |
| Press Esc while holding | The dictation is thrown away |
| Tap Right Ctrl quickly | Nothing (taps under 250 ms are ignored) |
| Right Ctrl plus another key | A normal shortcut. Nothing is recorded |

- Say "new line" or "new paragraph" for line breaks.
- Name three or more things, or count them off ("first... second... third..."), and you get a list.
- The tray icon has Pause, Settings, Word list, Logs, Restart and Quit.

## Settings

`%APPDATA%\OpenFlow\config.toml` holds every option, each with a comment. The common ones:

- `hotkey.key`: the key to hold, for example `"right_alt"`, `"f13"` or `"left_ctrl+left_win"`
- `audio.device`: part of your microphone's name, if the Windows default isn't the one you want
- `cleanup.styling`: `casual`, `semi-casual`, `semi-formal` or `formal`
- `cleanup.enabled`: turn the cleanup step off to paste exactly what was heard
- `insert.method`: `"paste"` (default) or `"type"` to send key presses instead of using the clipboard

Pick Restart from the tray menu after editing.

## Word list

Names and jargon go in `%APPDATA%\OpenFlow\dictionary.txt`, one per line. OpenFlow guesses how a term gets heard (`GoHighLevel` catches "go high level", `NASA` catches "n a s a"), and you can add your own after an equals sign:

```
GoHighLevel
Kubernetes = cooper netties, kuber nettis
```

Changes apply on your next dictation.

## Privacy

- Everything runs locally. The only network traffic is the one-time model downloads (Hugging Face and Ollama).
- Audio lives in memory only while you hold the key and is never written to disk, unless you turn on `debug.save_audio`.
- Pasted text is marked so it stays out of Windows clipboard history (Win+V) and cloud clipboard sync.

## Safety and resource limits

- The microphone is open only while you hold the key, so the Windows microphone indicator shows exactly when OpenFlow is listening.
- Recording stops on its own after 5 minutes (`hotkey.max_seconds`).
- If Windows ever loses the key release, a watchdog sees the key is up within a tenth of a second and stops.
- Taps, shortcuts and Esc never paste anything.
- OpenFlow never presses Enter, so a chat box never sends early.
- Cleanup has a 3 second limit. If it's slow, or the cleaned text contains a lot of words you never said, the raw transcript is pasted instead and the log says why.
- When idle: about 90 MB of RAM across its processes, 0% CPU, no GPU memory. The speech model (about 750 MB of RAM) loads on your first press and unloads after 20 idle minutes. Ollama frees the cleanup model's GPU memory 10 minutes after your last dictation.
- A small supervisor starts OpenFlow again if it crashes, up to 5 times in 10 minutes. Quit from the tray stops it for good, until you next sign in.

## Troubleshooting

- **Nothing happens when I hold Right Ctrl.** Check the tray icon is there and not paused (gray), then check the log via Logs in the tray menu.
- **Text doesn't show up in one app.** If the app runs as administrator, reinstall with `-Elevated`. Git Bash and other mintty windows paste with Shift+Insert, which is already set up. Add others under `insert.paste_keys`.
- **It's using the wrong microphone.** Set `audio.device` to part of the microphone's name.
- **No cleanup, just raw text.** Run `ollama list` and check `hf.co/superwhisper/s1-mini-GGUF:Q4_K_M` is there. If Ollama says it needs a newer version, update it from ollama.com.
- **A game uses Right Ctrl.** Pause OpenFlow from the tray while you play, or pick another `hotkey.key`.

## Uninstall

```powershell
powershell -ExecutionPolicy Bypass -File scripts\uninstall.ps1
```

Add `-Purge` to also delete your settings, word list, logs and the speech models. `ollama rm hf.co/superwhisper/s1-mini-GGUF:Q4_K_M` frees the cleanup model.

## Development

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

- `python -m openflow --console` runs OpenFlow with the log in your terminal (quit the installed copy first).
- `python -m openflow --simulate tests\fixtures\audio\list.wav` runs one dictation from a file and pastes it into the focused window.
- `scripts\bench_asr.py` times the speech model. `scripts\bench_cleanup.py qwen3.5:4b "hf.co/superwhisper/s1-mini-GGUF:Q4_K_M=s1"` scores cleanup models on `tests\fixtures\cleanup.jsonl`.
- `tests\e2e_hotkey.py` presses real keys to test the hotkey, so run it only when nobody is using the keyboard.
- `scripts\make_fixtures.ps1` rebuilds the test audio with the built-in Windows voice.

## Credits

- [NVIDIA Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) (CC BY 4.0), using the ONNX export by istupakov, run with [onnx-asr](https://github.com/istupakov/onnx-asr) (MIT)
- [Silero VAD](https://github.com/snakers4/silero-vad) (MIT)
- [S1-mini](https://huggingface.co/superwhisper/s1-mini-GGUF) by Superwhisper (Apache 2.0), run in [Ollama](https://ollama.com)
- ONNX Runtime, NumPy, sounddevice, pystray and Pillow

## License

MIT
