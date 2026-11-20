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
- `{"type":"transcript_partial","speaker":"them"|"me","text":str,"ts":float}`: live text of an utterance
  still in progress (re-sent as it grows; `ts` = the utterance's start time, which the final
  `transcript` entry for it reuses, so a `transcript` with the same speaker and `ts` supersedes it).
  `text` `""` means discard the partial (utterance dropped/muted/filtered). Partials are never added
  to transcript history and are re-sent to a client that connects mid-utterance.
- `{"type":"answer_start","id":int,"mode":str,"typed":str|null}`
- `{"type":"answer_delta","id":int,"text":str}`
- `{"type":"answer_end","id":int,"usage":{"input_tokens":int,"output_tokens":int,"cost_usd":float,"model":str,"stop_reason":str,"ttft_s":float,"elapsed_s":float}}`
  (`ttft_s` = trigger to first `answer_delta`, `elapsed_s` = trigger to `answer_end`, both including
  the screenshot/transcript settle wait; seconds, 2 decimals)
- `{"type":"answer_error","id":int,"message":str}`
- `{"type":"clear"}`
- `{"type":"session_cost","cost_usd":float}` (running total since launch)

Client → server:
- `{"type":"trigger","mode":"ask"|"screen"|"deeper"}`
- `{"type":"typed","text":str}`  (typed question; include screenshot + recent transcript too)
- `{"type":"clear"}`
- `{"type":"toggle","source":"them"|"me"}` (pause/resume a listening source)

Partial transcription (`aside/stt.py`): while an utterance is in progress (>= ~1.5 s) and whisper is
idle, the audio so far is transcribed as a partial, at a pause of >= ~240 ms or after ~2.7 s of
unbroken speech (never queued behind final utterances; one whisper call at a time). A partial is cut
where the final would be cut, so if it covers the whole utterance (speaker stopped, <= ~90 ms
uncovered) it is reused as the final text with no second whisper pass. Otherwise the utterance is
transcribed in full as before. Ask/Screen/typed still call `settle()` (ceiling `[stt] settle_timeout`,
default 4 s); if it hits the ceiling, the latest partials are appended to the transcript sent to Claude
as the newest line(s), marked "(still speaking, transcript may be incomplete)". `[stt] partials = false`
disables the feature. A whisper call costs ~1.2 s regardless of audio length (30 s encoder window), so
transcribing only a tail does not save time.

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

## Hands-free answer controls
- Extra global hotkeys (helper `hotkeys` mode, same ⌃⌥ modifiers): ⌃⌥↑ `ui_scroll_up`, ⌃⌥↓
  `ui_scroll_down`, ⌃⌥← `ui_prev`, ⌃⌥→ `ui_next`. Listed in `HOTKEY_LABELS` / `status.hotkeys`.
- `App.hotkey` broadcasts `ui_*` actions as `{"type":"ui","action":"scroll_up"|"scroll_down"|"prev"|"next"}`.
  The page scrolls the answer pane by ~70% of its height (smooth) or flips answer history (same as the
  ←/→ buttons); works in the normal window and `?overlay=1`.
- UI-only extras: a Copy button on the answer (raw markdown); footer shows `first text X s · done Y s`
  when `answer_end.usage` has `ttft_s`/`elapsed_s`; `{"type":"transcript_partial","speaker","text","ts"}`
  renders one dimmed line per speaker at the bottom of the transcript, dropped when the next final
  `transcript` for that speaker arrives (partials never enter the 200-line history).

## Speed options: prefetch and cache warm-up (both default off)
- Settings `prefetch_on_cue` (`[ui]`) and `prewarm` (`[llm]`) added to `settings.values`, `set_settings`
  and the panel. No new websocket message types; clients see only normal `answer_*` messages.
- Prefetch: on `question_cue` (auto_ask off, nothing streaming, cap not reached) the server runs a hidden
  Ask (screenshot + settle + transcript) with `Assistant.answer(..., remember=False)`, buffering deltas.
  Ask (hotkey/button/cue chip) within 30 s with no new final `them` entry since then adopts it:
  `answer_start` (ask), the buffer as one `answer_delta`, then live deltas; `ttft_s` is trigger -> first
  delta; memory/notes recorded once on completion via `Assistant.remember(mode, typed, text)`.
  Otherwise it is cancelled (new `them` entry, newer cue, other mode, Clear, 30 s expiry) and a normal Ask
  runs. Prefetch cost is booked to session/today spend when it finishes (a prefetch cancelled
  mid-stream has no usage, so its partial cost is not counted); discards log a line in the notes.
- Warm-up: `Assistant.prewarm()` sends a non-streaming `max_tokens=0` request with the same model,
  system blocks, thinking, effort and betas as a real ask (bills only the cache write/read) and returns
  usage. The server warms at startup, when model/effort/thinking/profile/context change, and every
  ~4.5 min only while idle; never with `ASIDE_FAKE_LLM` or once the daily cap is reached.

## Apple streaming transcription (optional engine)
- `[stt] engine = "whisper" | "apple"` (default `whisper`), `apple_locale = "en-US"`. With `apple`, no VAD segmenter or
  whisper queue is used: each source's raw PCM (still dropped while that source is paused/muted) is written to its own
  `aside-helper stt --locale L` process (`aside/apple_stt.py`; restarted with backoff if it dies).
- Helper protocol: stdin = 16 kHz mono s16le PCM; stdout JSON lines `{"type":"ready"}`,
  `{"type":"volatile"|"final","text","start","end"}` (audio seconds from stream start; a volatile's `end` is just the
  amount of audio fed so far), `{"type":"error","message"}`. Progress (model download %) goes to stderr. Uses
  `SpeechAnalyzer` + `SpeechTranscriber` (`.volatileResults`, `.audioTimeRange`), converts to the analyzer's preferred
  format with AVAudioConverter if needed, installs the locale model via `AssetInventory` on first use, and exits when the
  parent dies or stdin closes (after finalizing). No Speech Recognition (TCC) prompt is needed for buffer input.
- Python: finals (one per sentence/phrase, text carries punctuation) become `Transcript` entries -> `on_entry`
  (same path as whisper, so question cues/notes work per final); volatiles become `Transcript` partials and
  `transcript_partial` messages (cleared when the final arrives or the source is paused). Timestamps = wall time of
  audio-time 0 + `start` (re-anchored after pause gaps).
- Ask: `AudioManager.settle()` delegates to `AppleSTT.settle()`: wait up to 0.4 s for the in-progress final to land;
  if a partial is still there it returns False and the server's existing fallback (`recent(include_partials=True)`) uses
  the latest volatile text marked "(still speaking...)". Apple finals trail the volatile text by ~0.2-0.3 s
  (fast mode), so Ask often finds the final already in; otherwise it runs on the volatile.
- Helper flags: `--locale`, `--accurate` (drop `fastResults`; results then arrive in ~4 s bursts, same WER, so
  `[stt] apple_fast = true` is the default). `contextualStrings` (glossary terms) had no effect on WER in tests and is not used.
- Measured (`evals/stt_bench.py`, synthetic interview audio, 3 scenarios): whisper WER 2.5% them / 1.9% me, text ~1.7 s
  (them alone) to ~2.6 s (them+me sharing one worker) after the end of a turn (p50); apple fast WER 9.9% them / 5.8% me
  (mostly jargon, "MCP"/"Carnot"), final ~0.4-0.9 s p50 (p90 0.9-1.3 s), volatile text complete ~0.2-0.7 s. Default stays
  whisper.
- `[stt] them_end_silence_ms` (whisper path; 0 = 700 ms) closes the "them" utterance sooner: 500 saved only ~0.05-0.1 s p50
  with no WER change and no new mid-sentence splits on the test audio, so the default is unchanged.

## Menu-bar app (Aside.app)

`helper/Sources/AsideApp` is a menu-bar-only app (LSUIElement) built into `~/Applications/Aside.app` by `scripts/build-app.sh`. Opening it spawns `run.sh` in its own process group (stdout/stderr to `~/Library/Logs/Aside/aside.log`, `ASIDE_PARENT_PID` set so Python exits if the app dies). Quit posts `/control/quit`, then SIGTERM/SIGKILL to the group after 4 s / 7 s. If Python exits 0 on its own (panel gear → Quit Aside), the app quits too; a non-zero exit shows an alert with the log tail. Reopening the app while it runs posts `/control/show`.

Server endpoints for it (127.0.0.1 only):
- `GET /status` → `{ok, stt_ready, listening, muted, today_usd, overlay, pid}`
- `POST /control/<action>` with header `X-Aside: 1` (rejects cross-site requests): `show`, `hide`, `toggle_overlay` (overlay only), `window` (opens the Chrome app window), `quit`.

The overlay helper reads `show` / `hide` / `toggle` lines on stdin.
