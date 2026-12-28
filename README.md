# Hey IK — hands-free Windows voice assistant

Hey IK is a calm, on-demand co-pilot for a low-vision older adult on **Windows 10 (64-bit, version 1809 or newer)** and **Windows 11**. It does not use Windows 11-only APIs.

Say **"Hey IK"**, wait for the soft chime, then speak naturally. A large high-contrast banner at the top of the screen shows **Listening...**, **Thinking...**, or **Speaking...** without taking keyboard focus from Gmail, Word, or WhatsApp:

- "What's on my screen?"
- "Do I have any notifications?"
- "Open Chrome."
- "Find the hospital bill."
- "Summarize that PDF."
- "Check my emails." / "Check my Yahoo."
- "Any WhatsApp messages?"
- "Stop." or "Quiet." to cut speech immediately.

The app lives in the system tray, starts with Windows, and keeps API keys and email settings in `%APPDATA%\HeyIKAssistant` so upgrades never wipe them.

---

## What IK needs to do once

The default setup is **100% free** and does not need a credit card.

1. Create a free **Groq** key at [console.groq.com](https://console.groq.com) and a free **OpenRouter** key at [openrouter.ai](https://openrouter.ai).
2. Create a **"Hey IK"** wake-word model (free Picovoice `.ppn`, or openWakeWord).
3. Put those keys and the Gmail/Yahoo **App Passwords** in `.env`.
4. Build or download `HeyIK-Setup.exe`.
5. Install it on the Windows 10 laptop (SmartScreen: **More info → Run anyway**).
6. Allow microphone access, and optionally install Everything for instant file search.

Speech uses Groq Whisper. The assistant brain uses Groq first, then OpenRouter free models if Groq is busy. Voice output uses `$0` `edge-tts`, with Windows SAPI5 if the internet drops. OpenAI and Gemini AI Studio stay available as optional paid / AI Studio providers.

The rest of this README is the step-by-step version of that list.

---

## 1. Get the "Hey IK" wake word

The spoken name is configurable in `settings.yaml` (`wake_word.phrase`). The default is **Hey IK**.

### Option A — Picovoice Porcupine (recommended, about a minute)

1. Create a free account at [https://console.picovoice.ai/](https://console.picovoice.ai/).
2. Open **Porcupine**, type the wake phrase `Hey IK`, choose **English**, and train it.
3. Download the **Windows** model. Unzip it and keep the `.ppn` file.
4. Copy that file to:
   - `%APPDATA%\HeyIKAssistant\models\hey_ik.ppn` after install, or
   - `%APPDATA%\HeyIKAssistant\hey_ik.ppn`
5. Copy the Picovoice **AccessKey** into `.env` as `PICOVOICE_ACCESS_KEY`.
6. Leave `wake_word.engine: porcupine` in `settings.yaml`.

### Option B — openWakeWord (fully offline / open source)

1. Train a custom **Hey IK** model with the openWakeWord Colab notebook: [training_models.ipynb](https://github.com/dscripka/openWakeWord/blob/main/notebooks/training_models.ipynb).
2. Export the `.onnx` file.
3. Copy it to `%APPDATA%\HeyIKAssistant\models\hey_ik.onnx`.
4. Set `wake_word.engine: openwakeword` in `settings.yaml`.

### Fallback hotkey

If the room is noisy, press **F9** (configurable) to start listening. PowerToys Keyboard Manager can remap Caps Lock to F9 if that is easier.

If no wake-word model is present, the tray app still runs and the F9 hotkey works.

---

## 2. Free Groq + OpenRouter keys (default)

1. Open [https://console.groq.com](https://console.groq.com), sign up (no credit card), and create an API key.
2. Open [https://openrouter.ai](https://openrouter.ai), sign up, and create an API key.
3. Paste them into `.env`:

```text
GROQ_API_KEY=your-groq-key
OPENROUTER_API_KEY=your-openrouter-key
```

Leave `settings.yaml` on the defaults. Hey IK will:

- Transcribe speech with Groq `whisper-large-v3-turbo`, then `whisper-large-v3` if the first model is rate-limited.
- Handle email, files, and app launch with Groq `openai/gpt-oss-120b`, then `qwen/qwen3.8-27b`, then OpenRouter `z-ai/glm-5.3:free` and `openrouter/free`.
- Handle screen questions with one resized screenshot on Groq `qwen/qwen3.8-27b`, then OpenRouter `nvidia/nemotron-3.5-super-vl:free`, `google/gemma-4-31b-it:free`, and `openrouter/free`.
- Skip any provider whose key is missing, and automatically try the next model on HTTP 429, 5xx, or timeout.

Optional: add Gemini AI Studio (`GEMINI_API_KEY`, `https://generativelanguage.googleapis.com/v1beta/openai/`) or OpenAI (`OPENAI_API_KEY`) as extra blocks in `llm.text_chain` / `llm.vision_chain`.

---

## 3. Configure `.env` and `settings.yaml`

After install, open:

```text
%APPDATA%\HeyIKAssistant\
```

You can also right-click the tray icon → **Open settings folder**.

### `.env` (secrets only)

Copy `.env.example` if the installer did not already create `.env`, then fill in:

| Variable | What to put |
| --- | --- |
| `GROQ_API_KEY` | Free Groq key. Default speech-to-text and first brain/vision provider |
| `OPENROUTER_API_KEY` | Free OpenRouter key. Used when Groq is missing or rate-limited |
| `OPENAI_API_KEY` | Optional. Only if you add OpenAI to a chain or set `stt.provider: openai` |
| `GEMINI_API_KEY` | Optional Gemini AI Studio key, if you add Gemini to a chain |
| `DEEPGRAM_API_KEY` | Optional. Only if `stt.provider` is `deepgram` |
| `PICOVOICE_ACCESS_KEY` | Porcupine AccessKey |
| `GMAIL_ADDRESS` | Full Gmail address |
| `GMAIL_APP_PASSWORD` | Gmail **App Password**, not the normal password |
| `YAHOO_ADDRESS` | Full Yahoo address |
| `YAHOO_APP_PASSWORD` | Yahoo **App Password** |

Never paste these values into a chat or email.

#### Gmail App Password

1. Turn on 2-Step Verification for the Google account.
2. Open [https://myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords).
3. Create an app password named `Hey IK`.
4. Paste the 16-character password into `GMAIL_APP_PASSWORD`.

Gmail IMAP must be enabled (Gmail → Settings → Forwarding and POP/IMAP).

#### Yahoo App Password

1. Open Yahoo Account Security.
2. Generate an app password named `Hey IK`.
3. Paste it into `YAHOO_APP_PASSWORD`.

#### Other email providers

Add another block under `email.accounts` in `settings.yaml`. No code change is required:

```yaml
email:
  accounts:
    - name: Gmail
      preset: gmail
      username_env: GMAIL_ADDRESS
      password_env: GMAIL_APP_PASSWORD
    - name: Yahoo
      preset: yahoo
      username_env: YAHOO_ADDRESS
      password_env: YAHOO_APP_PASSWORD
    - name: Work
      username: me@company.com
      username_env: WORK_ADDRESS
      password_env: WORK_APP_PASSWORD
      imap_host: imap.company.com
      imap_port: 993
      smtp_host: smtp.company.com
      smtp_port: 587
      smtp_starttls: true
```

Presets included: `gmail`, `yahoo`, `outlook`, `icloud`.

### `settings.yaml` (preferences)

Useful knobs:

- `voice.edge_voice`: default `en-NG-AbeoNeural`. Other good options: `en-GB-RyanNeural`, `en-US-AndrewNeural`.
- `stt.provider`: `groq` (free default), or optional `openai` / `deepgram`. Groq sends a Nigerian English prompt hint.
- `llm.text_chain` / `llm.vision_chain`: ordered OpenAI-compatible fallbacks (`base_url`, `api_key_env`, `model`).
- `wake_word.sensitivity`: raise toward `0.7` if it misses "Hey IK"; lower toward `0.4` if it wakes too often.
- `ui.status_overlay_enabled`: `true` by default. Set `false` to hide the on-screen Listening / Thinking / Speaking banner.
- `privacy.blocklist`: extra window-title words that should pause screenshots and typing.

---

## 4. Build or download `HeyIK-Setup.exe`

### Download a CI build

If this repo is on GitHub, open **Actions → Build Windows installer**, wait for the `windows-latest` job, and download the `HeyIK-Setup` artifact.

### Build on a Windows PC

Requirements: Windows 10/11 x64, Python 3.11 64-bit, [Inno Setup 6](https://jrsoftware.org/isinfo.php).

```powershell
powershell -ExecutionPolicy Bypass -File build\build.ps1
```

That script installs dependencies, runs tests, builds a PyInstaller **onedir / windowed** bundle (`build/hey_ik.spec`), and compiles `dist\HeyIK-Setup.exe` with `build/installer.iss`.

The installer:

- Targets `MinVersion=10.0.17763` (Windows 10 1809+).
- Installs binaries to `%LOCALAPPDATA%\HeyIKAssistant` (no admin rights).
- Leaves `%APPDATA%\HeyIKAssistant` (`settings.yaml`, `.env`, models, `logs/`) untouched on upgrade.
- Adds a Start Menu shortcut, optional desktop shortcut, auto-start on login, and a normal uninstaller.

---

## 5. Install on the Windows 10 laptop

1. Copy `HeyIK-Setup.exe` to the laptop.
2. Run it. Because this is a private unsigned build, Windows SmartScreen may warn you: click **More info → Run anyway**.
3. Finish the installer. Leave **Start Hey IK when Windows starts** checked.
4. When Windows asks for microphone access, allow it.
5. If notifications should be read aloud, allow notification access if Windows prompts. If WinRT access is denied (common for unpackaged apps on Windows 10), Hey IK falls back to a read-only copy of the Action Center database and never crashes.
6. Say **Hey IK** and ask "What's on my screen?"

### Optional one-time helpers

- **Everything** (voidtools): install it and keep `es.exe` on PATH, or drop `es.exe` next to the app. File search then covers the whole PC in milliseconds. Without it, Hey IK uses Windows Search and then Desktop / Documents / Downloads.
- **PowerToys**: Find My Mouse / Mouse Highlighter, and optional Caps Lock → F9.
- Display scale 150–175% and a large cursor help residual vision.

---

## Everyday use

| Say this | What happens |
| --- | --- |
| Hey IK, what's on my screen? | Summarizes the active window, visible text, and notifications |
| Do I have any notifications? | Reads recent Action Center toasts in plain English |
| Open Chrome / Open WhatsApp | Launches the app |
| Find the hospital bill | Searches files; if several match, reads the names and asks which one |
| Summarize that PDF / Read it from the start | Reads PDF, Word, or text without opening a heavy viewer |
| Check my emails / Check my Yahoo | Unread summary across accounts or one inbox |
| Reply saying I'll call him at 6 | Drafts the message, reads it back, waits for **yes** / **send it** / **go ahead** |
| Stop / Quiet | Cuts speech immediately |
| F9 | Starts listening without the wake word |
| Tray → Listen now | Same as F9; the status banner appears on screen |

Sending email or WhatsApp, deleting a file, submitting a form, and clicking Buy / Pay / Confirm always pause for a spoken confirmation. Anything other than a clear yes cancels.

If the active window looks like banking, a password manager, a UAC prompt, or a password field, Hey IK says it is pausing for privacy and will not screenshot or type.

---

## Run from source (developers)

Python 3.11+ 64-bit.

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements-windows.txt
pip install -r requirements-dev.txt
python scripts\generate_assets.py
python scripts\fetch_silero_vad.py
copy .env.example .env
copy settings.example.yaml settings.yaml
python -m assistant
```

On Linux or macOS you can still run the test suite:

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Windows-only packages (`uiautomation`, `winsdk`, Porcupine) are optional for tests; those layers are mocked.

---

## Project layout

```text
assistant/
  main.py              Tray icon and session loop
  config.py            settings.yaml + .env
  windows_com.py       COM / UIAutomation init for worker threads
  ui/status_overlay.py High-contrast Listening / Thinking / Speaking banner
  audio/               Wake word, VAD recorder, STT, TTS, Stop interrupt
  perception/          Screenshots, UI Automation, Windows 10/11 notifications
  tools/               Apps, files, email, WhatsApp, tiered clicking
  agent/               Orchestrator, prompts, hardcoded safety.py
build/
  hey_ik.spec          PyInstaller onedir / windowed
  installer.iss        Inno Setup, MinVersion=10.0.17763
  build.ps1            One-command Windows build
```

Persistent user data: `%APPDATA%\HeyIKAssistant`  
Binaries: `%LOCALAPPDATA%\HeyIKAssistant`  
Logs: `%APPDATA%\HeyIKAssistant\logs\hey_ik.log` (no screenshots or secrets)

---

## Safety and privacy

- Confirmation is enforced in `assistant/agent/safety.py`, not only in the prompt.
- API keys and App Passwords stay in `.env`. The assistant never reads or types personal passwords.
- Banking, password-manager, UAC, and password-field screens pause screenshots and auto-typing.

---

## Troubleshooting

- **No chime / no wake:** check the microphone privacy toggle in Windows Settings → Privacy → Microphone. Confirm the `.ppn` or `.onnx` file is in `%APPDATA%\HeyIKAssistant\models`.
- **It hears you but does not answer:** `GROQ_API_KEY` and `OPENROUTER_API_KEY` are missing. Basic commands still work through the local fallback. Check `%APPDATA%\HeyIKAssistant\logs\hey_ik.log` for which fallback model was used.
- **Email login failed:** use an App Password, not the normal mailbox password.
- **Notifications empty:** Windows 10 may deny WinRT access to unpackaged apps. The database fallback still works if `%LOCALAPPDATA%\Microsoft\Windows\Notifications\wpndatabase.db` is readable.
- **Logs:** tray icon → Open logs.
- **What's on my screen / UI Automation fails with CoInitialize:** the installed app initializes COM on each voice-session thread. If a source checkout still logs `Can not load UIAutomationCore.dll`, update to this build. Windows 10 already includes UI Automation; the XP KB971513 note in that error does not apply.
- **Status banner missing:** confirm `ui.status_overlay_enabled: true` in `%APPDATA%\HeyIKAssistant\settings.yaml`.

---

## Running cost

The default Groq + OpenRouter setup is **$0**. Wake word, VAD, UI Automation, file search, PDF reading, IMAP/SMTP, `edge-tts`, and SAPI5 are local or free. Groq and OpenRouter free tiers are rate-limited; Hey IK falls over to the next free model automatically. Optional OpenAI or Gemini keys are only needed if you add those providers.
