English | [한국어](README.ko.md)

# 👹 Dokkaebi Voice

A Windows app that plays what you type or say on your phone or PC **through your home PC's speakers in a spooky voice**.
It's a **family parenting helper**: lines like "If you don't brush your teeth… the dokkaebi is coming…" help kids listen to mom and dad.

> A *dokkaebi* is a goblin from Korean folklore. The app's interface is in Korean.

## Features
- **6 voices**: 👹 Monster · 🤫 Whisper (pans left and right) · 👻 Ghost · 😈 Demon · 🧚 Fairy (for praise) · 🔈 Plain. Adjustable pitch, depth, intonation, speed, pauses and reverb
- **Emotion from punctuation**: `!` louder · `?` rising, like a question · `,` short pause · `…` trailing off · `.` firm
- **Two ways to send**
  - 🏠 **Browser**: on the same Wi-Fi, scan a QR code — no app install (iPhone, Android, PC)
  - 📲 **Telegram**: from anywhere (LTE/5G) via a Telegram bot — text, 🎤 voice messages, buttons
- **Voice changer**: speak into your phone and it plays back transformed
- **🧬 Voice cloning**: speak in a voice taken from an audio file or a PC audio recording (runs on CPU, OpenVoice V2)
- Quick-phrase buttons, sound effects (knock, heartbeat, wind), max volume limit, pause receiving, runs in the background from the system tray, starts with Windows

## Installation (users)
1. Download `DokkaebiVoice_<version>.zip` from [Releases](../../releases) and extract it.
2. Run **`설치.bat`** (install). **도깨비 목소리** appears on the desktop and the app starts (no admin rights needed).
3. If **"Windows protected your PC"** appears on first launch, click **More info → Run anyway** (the app is not code-signed).
4. Click **Allow** if the firewall asks. See the **📱 Phone connection** menu in the app and [`사용법.md`](사용법.md) (Korean guide) for details.

Requirements: Windows 10/11 (64-bit), Edge WebView2 runtime (built into Windows 11), internet connection for text-to-speech

## Build from source (developers)
```bat
python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
python tools\download_models.py   :: voice cloning models (Hugging Face)
python app.py                     :: run directly
python build.py                   :: build dist\DokkaebiVoice\ and the release zip
```
Built with Python 3.12.

| File | Contents |
|---|---|
| `app.py` | Settings window (pywebview) · system tray · autostart · self-test (`--selftest`) |
| `core.py` | Settings · voice generation (edge-tts + emotion) · playback · HTTPS server for phones |
| `fx.py` | Effects (Praat PSOLA, whisper, reverb, etc.) · sound effect synthesis |
| `clone.py` | Voice cloning (OpenVoice V2 tone color converter) |
| `recorder.py` | PC audio recording (WASAPI loopback) |
| `telegram_bot.py` | Telegram bot (long polling, token encrypted with DPAPI) |
| `ui/app.html` · `static/index.html` | PC settings window · phone page |
| `installer/` | Install and uninstall scripts |

## Responsible use
- This is a tool to **help children, not to frighten them**. Keep scary lines short, and praise good behavior with the 🧚 Fairy voice. Use the max volume setting to protect children's ears.
- Use **voice cloning** only with your own voice or a consenting family member's, privately at home. Sharing audio that imitates someone as if it were really them may violate their voice and publicity rights. Output carries an inaudible AI audio watermark.
- Text-to-speech uses Microsoft Edge's Read Aloud service (unofficial), which may change or stop working at any time.

## License
**GNU GPL v3** — [`LICENSE`](LICENSE). For third-party components, see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) (Korean).
The `openvoice/` folder contains a modified part (tone color converter) of [OpenVoice](https://github.com/myshell-ai/OpenVoice) (MIT, © 2024 MyShell.ai).
