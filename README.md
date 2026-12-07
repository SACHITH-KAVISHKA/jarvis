<p align="center">
  <img src="docs/images/banner.png" alt="JARVIS — a voice-controlled personal assistant for Windows" width="100%">
</p>

# JARVIS

A voice-controlled personal assistant for your Windows PC. Say **"Hey Jarvis"**,
clap twice, or say **"wake up buddy"**, tell it what you want, and it **does it**:
opens apps, plays music, changes the volume, searches the internet, looks at your
screen or through your webcam, sets reminders, and answers out loud. It also works
from your phone through Telegram.

It's an original assistant *inspired by the idea* of the film's JARVIS. It uses no
film branding, dialogue or interface designs, and never claims to be the fictional
character.

> **Honesty first.** JARVIS only claims what it actually did: every action runs
> through a fixed list of tools and is logged. It cannot run arbitrary commands,
> edit or delete your files, read email, or send messages.

---

## The interface

No windows and no text: just an animated holographic core floating over your desktop.
Its color and motion show what JARVIS is doing.

<p align="center">
  <img src="docs/images/core-states.png" alt="The core in its five states: standing by, listening, working, speaking, needs attention" width="100%">
</p>

| Look | Meaning |
|---|---|
| Soft cyan, slow, semi-transparent | Standing by: say "Hey Jarvis" |
| Bright cyan, bars pulsing with your voice | Listening |
| Amber, spinning fast | Working on it |
| Cyan, pulsing with its voice | Speaking |
| Red | Needs attention: it says out loud what's wrong (e.g. microphone muted, backend restarting) |
| Grey | Microphone muted from the tray |

A rising chime means "I'm listening"; a falling one means "I didn't catch anything".
**Click** the core to talk, **drag** it to move it, **right-click** for
*Talk now / Type a command / Hide / Quit*.

## What you can say

| You say | JARVIS does |
|---|---|
| "Open Spotify" / "Open VS Code" / "Open Settings" | Launches any installed app (Start-menu and Microsoft Store apps) |
| "Close Chrome" | Closes the app politely (it can still ask you to save) |
| "Play lo-fi beats on YouTube" | Finds and plays the video |
| "Next song" / "Pause" | Media keys for Spotify, YouTube, etc. |
| "Set the volume to 30" / "Mute" | Exact volume control |
| "What's the weather?" / "…in London?" | Live weather (Open-Meteo) |
| "Who won the match last night?" / "What's the price of bitcoin?" | Live web search |
| "What's on my screen?" / "What does this error mean?" | Looks at your screen and explains |
| "Look at this" / "What is this?" (holding something up to the webcam) | Takes one webcam photo and tells you what it is |
| "Find more about it" / "Where can I buy it?" | Opens Chrome with search, shopping or image results for what it just identified |
| "Remind me in 10 minutes to check the oven" / "…at 18:30 to call mum" | Spoken reminder (and on Telegram) |
| "Remember that my sister's birthday is 3 May" | Long-term memory, used in later answers |
| "How's my PC doing?" | CPU, memory, disk, battery |
| "Take a screenshot" / "Open my Downloads" / "Lock the PC" | Done |
| "Shut down the computer" | Asks **"Are you sure?"** and waits for your spoken "yes" |
| "Go to sleep" / "That's all" | The core disappears until you wake it again |

### Waking JARVIS

| How | What happens |
|---|---|
| Say **"Hey Jarvis"** | Chime, then it listens |
| **Clap twice**, or **knock twice** on the laptop | It answers "Yes, sir?" and listens |
| Say **"Wake up buddy"** (or "wake up Jarvis") | It answers and listens |
| **Click** the core, or press **Ctrl+Alt+J** | Listens immediately (also stops it mid-sentence) |

All wake-up detection runs **offline on your PC**. Nothing is sent anywhere until
JARVIS is awake and you speak a request. Follow-ups work naturally: when JARVIS asks
you something, just answer, with no need to wake it again.

## How it works

<p align="center">
  <img src="docs/images/architecture.png" alt="Architecture: desktop app, backend agent, Google Gemini, tools, MySQL, Telegram" width="100%">
</p>

- **Desktop app** (`desktop/`): listens to the microphone, detects "Hey Jarvis"
  (openWakeWord), double claps and "wake up buddy" (Vosk) **offline**, records your
  request until you stop talking, and speaks the reply with a Microsoft neural voice
  (`en-GB-RyanNeural` by default, via edge-tts; Windows' own voice when offline).
  It starts the backend automatically, and a watchdog restarts it if it ever stops.
- **Backend** (`backend/`): a FastAPI agent. Gemini transcribes your speech, decides
  which tools to use, the backend runs them on your PC after a permission check, and
  Gemini phrases the answer. If a Gemini model is busy (503), over quota (429) or
  retired (404), it automatically falls back to another one.
- **One brain for every input:** the desktop voice app, Telegram (text **and voice
  notes**) and the optional web chat all share the same agent, memory and history.

## Quick start (Windows)

**You need:** Windows 10/11, **Python 3.10+**, **MySQL 8**, a microphone, and
(only for the optional web chat) **Node.js 20+**.

1. **Get the code**

   ```powershell
   git clone https://github.com/SACHITH-KAVISHKA/jarvis.git
   cd jarvis
   ```

2. **Create the database** (in the MySQL client):

   ```sql
   CREATE DATABASE jarvis CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
   ```

3. **Configure:** copy `.env.example` to `backend\.env` and set at least:
   - `DATABASE_URL`: your MySQL user and password
   - `AI_API_KEY`: a free Gemini key from <https://aistudio.google.com/apikey>
   - `HOME_LOCATION`: your city, for weather

4. **Start:** double-click **`start-jarvis.bat`**. The first run installs everything
   (a few minutes; it downloads the voice and wake-word models), creates the database
   tables, adds a **JARVIS** shortcut to your Desktop and Start Menu, and starts the
   assistant.

5. Look for the animated core in the bottom-right corner and say **"Hey Jarvis"**.

After that, just use the **JARVIS** shortcut. To launch it automatically, right-click
the tray icon and choose **Start with Windows**. `stop-jarvis.bat` stops everything;
`start-jarvis-with-web.bat` also starts the web chat and history at
<http://localhost:5173>.

### Telegram (optional)

1. In Telegram, message **@BotFather**, send `/newbot`, and copy the token into `TELEGRAM_BOT_TOKEN=`.
2. Restart JARVIS and message your bot. It replies with your chat ID.
3. Put that ID in `TELEGRAM_ALLOWED_CHAT_IDS=` and restart.

Then type or send **voice notes** ("open Spotify on my PC"). Reminders reach your
phone too. Strangers are refused before any AI call is made.

### Settings (`backend\.env`)

| Setting | Meaning |
|---|---|
| `AI_API_KEY` | Your Gemini key (required) |
| `AI_MODEL` | `gemini-3.5-flash-lite` (fast, recommended for voice), a bigger model such as `gemini-3.5-flash`, or `auto` (newest stable Flash) |
| `ADDRESS_AS` | How JARVIS addresses you: `sir`, `ma'am`, your name, or empty |
| `HOME_LOCATION` | City for weather questions |
| `DESKTOP_VOICE` | e.g. `en-GB-RyanNeural`, `en-GB-SoniaNeural`, `en-IN-PrabhatNeural` |
| `DESKTOP_CORE_SIZE` | Size of the animated core in pixels (160–520, default 340) |
| `DESKTOP_WAKE_THRESHOLD` | "Hey Jarvis" sensitivity, 0.2–0.95; lower wakes more easily |
| `DESKTOP_CLAP_WAKE`, `DESKTOP_CLAP_SENSITIVITY` | Double-clap wake on/off, and how soft a clap may be |
| `DESKTOP_WAKE_PHRASES` | Extra offline wake phrases, comma-separated |
| `CAMERA_INDEX` | Which webcam to use (`-1` = pick the real camera automatically) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_CHAT_IDS` | Phone access |

## Safety and privacy

- **Fixed tool list.** There is no "run any command" tool. Each tool validates its
  input: only `http(s)` web addresses, only your standard folders, and system
  processes can never be closed.
- **Risk levels.** *Safe*: search, weather, status, reminders. *Low-risk*: open/close
  apps, volume, screenshot, camera. *Confirmation required*: shut down, restart, sleep.
- **Confirmations are checked by code, not by the AI.** Your next reply must be a
  clear "yes", so "ok, play some music" can never confirm a shutdown, and a shutdown
  waits 60 seconds ("cancel shutdown" stops it).
- **Audit log.** Every action attempt is recorded in MySQL (`audit_logs`).
- **Privacy.** Wake-up detection is local. Your spoken requests, and any screenshot or
  webcam photo you ask about, go to Google Gemini. The webcam takes a single photo only
  when you ask (its light turns on) and never watches continuously. API keys and
  tokens stay in `backend\.env`, are never sent to the desktop or web UI, and never
  appear in logs.

## Limits

- JARVIS has to be running on your PC; it can't act while the PC is off or asleep.
- Thinking (Gemini) needs internet. Voice replies use the Windows voice when offline.
- Reminders are kept in memory, so they're lost if JARVIS restarts.
- Typical response times measured on a slow home connection: about 4.5 s for actions
  ("open Notepad"), 5–8 s for weather and reminders, about 10 s for web searches.
- On Gemini's free tier, Google Search grounding runs out quickly, so web search falls
  back to DuckDuckGo results.
- It can't operate websites for you (click and type), read email or calendars, or
  control smart-home devices yet.

## For developers

```
backend/    FastAPI + SQLAlchemy (async) + Alembic, MySQL 8
  app/agent/           Gemini function-calling loop, confirmations, notifications
  app/ai/              Gemini provider (model fallback), prompts, transcription
  app/tools/           Tool base, registry, permission manager
  app/tools/builtin/   apps, system, web, camera, assistant (reminders/memory/vision)
  app/integrations/    Telegram bot
desktop/    jarvis_desktop: holographic HUD (Tkinter + Pillow, layered window),
            wake word, clap and phrase detection, recorder, voice, tray, watchdog
frontend/   React + Vite web chat and history (optional)
docs/       architecture, API and development notes, README images
```

Run the tests:

```powershell
cd backend;  .venv\Scripts\python -m pytest              # 96 tests
cd desktop;  ..\backend\.venv\Scripts\python -m pytest   # 31 tests
cd frontend; npm test                                    # 39 tests
```

Run the desktop app with a console (shows logs):

```powershell
cd desktop; ..\backend\.venv\Scripts\python -m jarvis_desktop
```

Logs are in `%APPDATA%\JARVIS\logs`. API docs: <http://127.0.0.1:8000/docs>.

**Adding a tool:**

1. Subclass `Tool` in `backend/app/tools/builtin/`.
2. Give it a clear `description`, a JSON `input_schema` and the right `permission_level`.
3. Return a `ToolResult` with a short human `summary`.
4. Register it in `default_registry()`.

Gemini decides when to call it.

More detail: [`docs/architecture.md`](docs/architecture.md), [`docs/api.md`](docs/api.md),
[`docs/development.md`](docs/development.md).
