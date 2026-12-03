# OpenFlow

Hold a key, talk, let go. Your words land wherever your cursor is.

OpenFlow is a free, local voice dictation app for Windows, in the spirit of tools like Wispr Flow. It runs entirely on your own machine: no account, no word limit, and nothing you say leaves your computer.

- **Hold Right Ctrl and talk.** A bar appears the instant the key goes down, and your words fade in as you say them.
- **Let go.** The bar is gone the moment the key comes up, and your words are pasted into the app you're in: punctuated, capitalized, with the ums taken out and your word list applied.
- **Fast.** Text is usually on screen 0.1 to 0.3 seconds after you let go.
- **Light.** About 800 MB of RAM, no GPU, and no CPU while you aren't talking.
- **Optional AI cleanup.** Turn it on to also fix misheard words (their/they're, write/right), self-corrections ("Tuesday, no wait, Wednesday"), spoken emails and lists, with a local model in Ollama.

## How it works

1. The microphone opens when you press the key and closes when you let go.
2. Silero VAD splits your speech at pauses, and NVIDIA Parakeet TDT 0.6B v3 transcribes each piece on the CPU, about 25 to 30 times faster than real time on a 6-core desktop chip. The piece you're in the middle of is re-read every half second for the live bar.
3. When you let go, filler words are removed and your word list is applied. With AI cleanup on, Gemma 4 E4B also edits the text through Ollama, in about a tenth of a second.
4. The text is pasted with Ctrl+V, and your clipboard is put back the way it was.

## Requirements

- Windows 10 or 11
- Python 3.11, 3.12 or 3.13 ([python.org](https://www.python.org/downloads/), tick "Add python.exe to PATH")
- About 650 MB of disk for the speech model
- Any recent CPU. No GPU needed.
- For the optional AI cleanup: [Ollama](https://ollama.com/download), about 7 GB of disk and a GPU with 6 GB or more

## Install

```powershell
git clone https://github.com/EvanHite/openflow.git
cd openflow
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

The installer:

1. creates a Python environment in `.venv` and installs the dependencies
2. downloads the speech models to `%LOCALAPPDATA%\OpenFlow\models`
3. copies the default settings and word list to `%APPDATA%\OpenFlow`
4. registers a Task Scheduler task so OpenFlow starts every time you sign in, and starts it now

Add `-Cleanup` to also set up the AI cleanup (it pulls `gemma4:e4b` into Ollama and turns cleanup on).

When it's done, there's a bars icon in the system tray. Hold Right Ctrl and talk.

Windows doesn't let normal apps paste into windows running as administrator. If you want OpenFlow to work there too, run the installer from an administrator PowerShell with `-Elevated`.

## Use

| Do this | What happens |
| --- | --- |
| Hold Right Ctrl and talk | Your words appear live in the bar |
| Let go | Your text is pasted where your cursor is |
| Press Esc while holding | The dictation is thrown away |
| Tap Right Ctrl quickly | Nothing (taps under 250 ms are ignored) |
| Right Ctrl plus another key | A normal shortcut. Nothing is recorded |

- With AI cleanup on, say "new line" or "new paragraph" for line breaks, and name three or more things (or count them off) to get a list.
- The tray icon has Pause, Settings, Word list, Logs, Restart and Quit.

## Settings

`%APPDATA%\OpenFlow\config.toml` holds every option, each with a comment. The common ones:

- `hotkey.key`: the key to hold, for example `"right_alt"`, `"f13"` or `"left_ctrl+left_win"`
- `audio.device`: part of your microphone's name, if the Windows default isn't the one you want
- `cleanup.enabled`: turn on the AI cleanup (needs Ollama and `ollama pull gemma4:e4b`)
- `cleanup.model`: `gemma4:e4b` fixes the most; `hf.co/superwhisper/s1-mini-GGUF:Q4_K_M` with `style = "s1"` is much lighter but doesn't fix misheard words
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

- Everything runs locally. The only network traffic is the one-time model download (Hugging Face, plus Ollama if you turn on AI cleanup).
- Audio lives in memory only while you hold the key and is never written to disk, unless you turn on `debug.save_audio`.
- Pasted text is marked so it stays out of Windows clipboard history (Win+V) and cloud clipboard sync.

## Safety and resource limits

- The microphone is open only while you hold the key, so the Windows microphone indicator shows exactly when OpenFlow is listening.
- Recording stops on its own after 5 minutes (`hotkey.max_seconds`).
- If Windows ever loses the key release, a watchdog sees the key is up within a tenth of a second and stops.
- Taps, shortcuts and Esc never paste anything.
- OpenFlow never presses Enter, so a chat box never sends early.
- AI cleanup has a 3 second limit. If it's slow, or the cleaned text contains a lot of words you never said, the raw transcript is pasted instead and the log says why.
- When idle: about 800 MB of RAM, 0% CPU, no GPU memory. The speech model loads when OpenFlow starts and stays in memory so every press is instant (`speech.unload_after_min` frees it after a quiet spell if you'd rather have the memory back). With AI cleanup on, Ollama keeps Gemma in GPU memory (about 4.7 GB) for 60 minutes after your last dictation.
- A small supervisor starts OpenFlow again if it crashes, up to 5 times in 10 minutes. Quit from the tray stops it for good, until you next sign in.

## Troubleshooting

- **Nothing happens when I hold Right Ctrl.** Check the tray icon is there and not paused (gray), then check the log via Logs in the tray menu.
- **Text doesn't show up in one app.** If the app runs as administrator, reinstall with `-Elevated`. Git Bash and other mintty windows paste with Shift+Insert, which is already set up. Add others under `insert.paste_keys`.
- **The bar says "Can't open the microphone".** Check the mic is plugged in and shows up under Input in Windows Sound settings. OpenFlow picks up plugged and unplugged mics and waking from sleep on its own, and re-reads the device list before giving up, so the next press works once Windows sees the mic.
- **It's using the wrong microphone.** Set `audio.device` to part of the microphone's name.
- **AI cleanup is on but text comes out unedited.** Run `ollama list` and check `gemma4:e4b` is there, then look in the log for "cleanup skipped". If Ollama says it needs a newer version, update it from ollama.com.
- **A game uses Right Ctrl.** Pause OpenFlow from the tray while you play, or pick another `hotkey.key`.

## Uninstall

```powershell
powershell -ExecutionPolicy Bypass -File scripts\uninstall.ps1
```

Add `-Purge` to also delete your settings, word list, logs and the speech models. If you used AI cleanup, `ollama rm gemma4:e4b` frees that model.

## Development

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

- `python -m openflow --console` runs OpenFlow with the log in your terminal (quit the installed copy first).
- `python -m openflow --simulate tests\fixtures\audio\list.wav` runs one dictation from a file and pastes it into the focused window.
- `scripts\bench_asr.py` times the speech model. `scripts\bench_cleanup.py gemma4:e4b "hf.co/superwhisper/s1-mini-GGUF:Q4_K_M=s1" --cases=cleanup.jsonl --cases=cleanup_fixes.jsonl` scores cleanup models (on an RTX 5070, Gemma 4 E4B passed 39 of 40 at a 125 ms median; S1-mini passed 33 of 40 at 60 ms).
- `tests\e2e_hotkey.py` presses real keys to test the hotkey, so run it only when nobody is using the keyboard.
- `scripts\make_fixtures.ps1` rebuilds the test audio with the built-in Windows voice.

## Credits

- [NVIDIA Parakeet TDT 0.6B v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) (CC BY 4.0), using the ONNX export by istupakov, run with [onnx-asr](https://github.com/istupakov/onnx-asr) (MIT)
- [Silero VAD](https://github.com/snakers4/silero-vad) (MIT)
- Optional cleanup models run in [Ollama](https://ollama.com): Gemma 4 E4B by Google, and [S1-mini](https://huggingface.co/superwhisper/s1-mini-GGUF) by Superwhisper (Apache 2.0)
- ONNX Runtime, NumPy, sounddevice, pystray and Pillow

## License

MIT
