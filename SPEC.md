# Aside — build spec (shared contract for all workers)

Aside is a local macOS assistant for live calls (tutoring, meetings, anything). It listens to
the call audio and your mic, transcribes locally, and on a global hotkey sends recent transcript
plus a screenshot of the *shared* monitor to Claude. The answer streams into a browser window
kept on a monitor that is NOT being screen-shared. No stealth tricks: the user shares one
monitor/window and keeps Aside on the other.

Target machine: Apple M4, 24 GB, macOS 26, Swift 6.4, uv 0.12, Homebrew, ffmpeg. Two displays:
display 1 = DELL 4K (main, usually shared), display 2 = built-in MacBook screen (Aside lives here).
User wears headphones, so the other side of the call is only audible via system audio.

## Layout

```
aside/                 Python package (run: `uv run python -m aside`)
  __main__.py          entry: load config, start everything, open UI window
  config.py            load config.toml (+ .env for ANTHROPIC_API_KEY)
  audio.py             sources -> VAD segmenter -> utterance queue
  stt.py               mlx-whisper worker -> transcript entries
  transcript.py        rolling transcript buffer
  hotkeys.py           spawns helper `hotkeys`, yields action names
  screen.py            screenshot of the shared display -> JPEG bytes
  llm.py               Claude streaming (owned by lead; interface below)
  server.py            aiohttp: GET / (static/index.html), GET /ws (websocket)
helper/                Swift package, product `aside-helper` (built to helper/.build/release/aside-helper)
static/index.html      single-page UI (no build step; CDN libs)
prompts/system.md      system prompt (owned by lead)
config.example.toml    copied to config.toml on first run if missing
pyproject.toml         uv project, Python >=3.12
run.sh                 builds helper if needed, then `uv run python -m aside`
```

## Swift helper CLI (`aside-helper`)

- `aside-helper audio [--app <bundle-id>]...` — capture system audio with ScreenCaptureKit
  (audio only, tiny/slow video config, `excludesCurrentProcessAudio = true`). Write raw
  **16 kHz mono signed 16-bit little-endian PCM** to stdout, continuously, no header. If `--app`
  given, only capture audio from those apps (e.g. `us.zoom.xos`, `com.google.Chrome`). Logs and
  errors go to stderr only. Exit non-zero with a clear stderr message if Screen Recording
  permission is missing.
- `aside-helper hotkeys` — register global hotkeys with Carbon `RegisterEventHotKey` (no
  Accessibility permission needed). On each press, print one line to stdout and flush:
  - ⌃⌥A → `ask`     (answer what was just said, transcript + screenshot)
  - ⌃⌥S → `screen`  (explain what's on screen, screenshot-focused)
  - ⌃⌥D → `deeper`  (go deeper on the last answer)
  - ⌃⌥X → `clear`
  Optional `--map ask=ctrl+opt+a,...` override is nice-to-have, not required.
- `aside-helper displays` — print JSON array of displays: `[{"index":1,"id":<CGDirectDisplayID>,"name":"...","width":..,"height":..,"main":true}, ...]`,
  index matching `screencapture -D` numbering (1-based, main first).

## Python interfaces

- Transcript entry: `{"speaker": "them" | "me", "text": str, "ts": float}` (epoch seconds).
  `them` = system audio, `me` = microphone. Neutral labels; this is not tutoring-specific.
- `Transcript.recent(seconds: float) -> str` renders lines like `[them] ...` / `[me] ...`.
- `screen.capture(display_index: int) -> bytes` JPEG, long edge downscaled to <= 2576 px,
  quality ~80. Use `screencapture -x -t jpg -D <n> <tmpfile>` then Pillow to resize.
- `llm.py` (lead writes this):
  ```python
  class Assistant:
      def __init__(self, cfg: dict): ...
      async def answer(self, mode: str, transcript: str, image_jpeg: bytes | None,
                       typed: str | None = None):
          """async generator yielding ("delta", str) then exactly one ("done", dict)
          where dict = {"input_tokens", "output_tokens", "cost_usd", "model", "stop_reason"}.
          Raises on API errors. mode in {"ask", "screen", "deeper", "typed"}.
          Keeps its own short history so "deeper" follows up on the last answer."""
      def reset(self): ...
  ```

## WebSocket protocol (`/ws`, JSON text frames)

Server → client:
- `{"type":"status","listening":{"them":bool,"me":bool},"model":str,"capture_display":int,"hotkeys":{"ask":"⌃⌥A",...},"stt_ready":bool}`
- `{"type":"transcript","speaker":"them"|"me","text":str,"ts":float}`
- `{"type":"answer_start","id":int,"mode":str,"typed":str|null}`
- `{"type":"answer_delta","id":int,"text":str}`
- `{"type":"answer_end","id":int,"usage":{"input_tokens":int,"output_tokens":int,"cost_usd":float,"model":str,"stop_reason":str}}`
- `{"type":"answer_error","id":int,"message":str}`
- `{"type":"clear"}`
- `{"type":"session_cost","cost_usd":float}` (running total since launch)

Client → server:
- `{"type":"trigger","mode":"ask"|"screen"|"deeper"}`
- `{"type":"typed","text":str}`  (typed question; include screenshot + recent transcript too)
- `{"type":"clear"}`
- `{"type":"toggle","source":"them"|"me"}` (pause/resume a listening source)

On connect the server sends `status`, then the last ~50 transcript entries, then the latest
answer (as start/delta/end) if one exists.

## Config (`config.toml`)

```toml
[llm]
model = "claude-sonnet-5-5"
effort = "low"          # ask/screen/typed
deeper_effort = "high"  # deeper
max_tokens = 4000
transcript_seconds = 120

[audio]
system_apps = []        # e.g. ["us.zoom.xos"]; empty = all system audio
mic = true
mic_device = ""         # "" = default input

[stt]
model = "mlx-community/whisper-large-v3-turbo"
language = "en"

[screen]
capture_display = 1     # the monitor you share

[server]
port = 8765
open_window = true      # open Chrome --app window on launch
```


## Additions: test mode, settings, notes, cap, cue, mute

- `ASIDE_TEST=1`: no hotkeys helper, overlay, Chrome window, audio or whisper; STT reports ready.
  Accepts `{"type":"debug_transcript","speaker":"them"|"me","text":str}` (client -> server) to
  inject a transcript entry. `ASIDE_FAKE_COST=<usd>` makes answers report that cost (with
  `ASIDE_FAKE_LLM=1`). Run beside the real app with `ASIDE_PORT=<other>`.
- Hotkey ⌃⌥M -> helper prints `mute`; server pauses/resumes BOTH sources and broadcasts `status`,
  which now has `"muted": bool`. Hotkey labels include `"mute"`.
- Settings: server -> client `{"type":"settings","values":{model,effort,thinking,transcript_seconds,
  daily_cap_usd,auto_ask,capture_display},"options":{model:[..],effort:[..],thinking:[..],
  transcript_seconds:{min,max},capture_display:[{value,label}]}}` on connect and after changes.
  Client -> server `{"type":"set_settings","values":{...partial...}}`; validated, applied live,
  persisted to gitignored `settings.json`, which `aside/config.py` layers over config.toml at
  startup (config.toml is never rewritten). `auto_ask` (default false) uses credits.
- Session notes: `sessions/YYYY-MM-DD_HHMM.md` (gitignored) created at startup; transcript lines
  `HH:MM:SS [Them]/[Me] text` and answer blocks (time, mode, typed question, markdown, cost) are
  appended live; Clear does not delete it. `GET /notes` serves it as text/markdown attachment.
- Daily cap: per-day spend in `sessions/spend.json` (date -> usd), added on every answer_end. If
  `daily_cap_usd` > 0 and today's spend >= cap, no API call is made; `answer_error` "Daily cap
  reached ($X of $Y). Raise it in Settings." `session_cost` gains `today_usd`.
- Question cue: a new `them` entry that ends with `?` or starts with an interrogative/request
  (what, why, how, when, where, which, who, can, could, would, should, is, are, do, does, did,
  will, explain, walk me through, tell me about) and has >= 4 words broadcasts
  `{"type":"question_cue","text":str}`. UI shows a chip for ~8 s (click = Ask). With `auto_ask`
  on, the server triggers Ask itself, unless an answer is streaming or one started < 10 s ago.
