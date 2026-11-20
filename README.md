# Aside

A private, real-time assistant for live calls (tutoring, meetings, anything). It listens to the call and your mic, transcribes **locally** with Whisper, and when you press a hotkey it sends the last couple of minutes of conversation plus a screenshot of the monitor you're sharing to Claude. The answer streams into a window on your *other* monitor.

No stealth tricks: you share one monitor (or one window) in Zoom/Meet, and Aside lives on the monitor you don't share. Nothing about it appears in the call.

## Start and stop

| | |
|---|---|
| **Start** | ⌘Space (or Raycast/Alfred), type **Aside**, press Return. A speech-bubble icon appears in the menu bar and the panel shows up a few seconds later. |
| **Stop** | Click the speech-bubble icon in the menu bar → **Quit Aside**. (Also: panel gear → **Quit Aside**, click twice.) |
| **Lost the panel?** | ⌃⌥H, or open Aside again from Spotlight. |

What the menu-bar icon means: a bubble with lines = running; a bubble with dots = starting (the speech model takes ~10 s); `!` = stopped (click it for **Start Aside** or **Open Log**); a crossed-out mic = listening muted (⌃⌥M).

Everything else is in that menu too: hotkeys, your About Me files, session notes, **Check Setup…**, the log.

**First time only:** macOS asks to let **Aside** use Screen Recording and the Microphone. Allow both (System Settings > Privacy & Security > Screen & System Audio Recording / Microphone), then quit Aside and open it again. If something's missing, the menu shows a ⚠︎ line that opens the right settings page.

The app lives in `~/Applications/Aside.app`. To build or update it, run `./scripts/build-app.sh` (only needed after the Swift app code changes; Python, prompt and config changes need just a restart). Terminal still works too: `./run.sh` to start, Ctrl-C to stop; permissions then belong to your terminal app instead of Aside.

**Screen sharing:** the panel never shows up in a share. On macOS 26 the menu-bar icon does when you share a whole screen (macOS draws menu-bar icons itself). To hide the icon, turn Aside off in System Settings > Menu Bar; then stop Aside from the panel (gear → Quit Aside).

## Setup (once)

1. **API key.** Claim your Max plan's monthly API credit at claude.ai → Settings → Billing → API credits → *Link organization*, then create a key in the Claude Console. Put it in a file named `.env` in this folder:
   ```
   ANTHROPIC_API_KEY=sk-ant-...
   ```
2. **Install the app:**
   ```bash
   ./scripts/build-app.sh
   ```
   Then open **Aside** from Spotlight. The first start builds the Swift helper and downloads the Whisper model (~1.6 GB, one time), so it can take a few minutes.
3. **Permissions.** macOS asks for **Screen Recording** (screenshots + call audio) and **Microphone** for Aside. Allow both, then quit and reopen Aside. Hotkeys need no extra permission.

## Using it

1. Start your call. Share your **main monitor** (the Dell) or a single window on it.
2. Open Aside (⌘Space, "Aside"). The panel appears on top of everything and is hidden from screen sharing; drag it by the strip at the top.
3. When a question comes up, press a hotkey (works from any app, including while Zoom is focused):

| Hotkey | What it does |
|---|---|
| ⌃⌥A | **Ask** — answer what was just said (transcript + screenshot) |
| ⌃⌥S | **Screen** — explain/solve what's on the shared screen |
| ⌃⌥D | **Deeper** — go deeper on the last answer |
| ⌃⌥X | **Clear** (also wipes follow-up memory) |
| ⌃⌥M | **Mute** both microphones (press again to resume) |
| ⌃⌥H | Show/hide the invisible overlay |
| ⌃⌥↑ / ⌃⌥↓ | Scroll the answer (no mouse needed) |
| ⌃⌥← / ⌃⌥→ | Previous / next answer |

You can also type a question into the box at the bottom of the window.

**Follow-ups:** every question includes your last few answers and the last 5 minutes of conversation, so "wait, why is that?" gets answered in context. ⌃⌥X (Clear) wipes that memory for a fresh topic.

**About you (profile):** put your resume and any background (projects, team work, talking points) as `.md` or `.txt` files in `profile/`. Everything there is sent with every question, so "walk me through your SpaceX internship" gets first-person talking points built only from what's actually in your profile; Aside is instructed never to invent experience. The folder is gitignored. Edits apply on the next question.

**Context:** click **Context** to paste background for the call — who you're talking with, the course and textbook, your notes, a problem set, a resume and job description. It's sent with every question and saved in `context.md` (private; not in git).

Transcript lines are tagged **Them** (call audio) and **Me** (your mic). Click either dot in the status bar to pause that source.

**Question cue:** when the other person asks something, a "Question? ⌃⌥A" chip flashes (free, local detection; clicking it asks). Turn on **Auto-answer** in Settings to answer automatically (uses credits).

**Session notes:** every run saves a timestamped transcript + all answers to `sessions/` (private, gitignored). The **Notes** button downloads the current one.

**Settings (gear button):** model, thinking level, effort, transcript window, daily spend cap, auto-answer, capture display. Changes apply immediately and are saved in `settings.json` (gitignored), which overrides `config.toml`. With a **daily cap** set, Aside stops answering once today's spend reaches it; today's spend shows in the status bar.

**Speed options** (all in Settings or config, all off by default):
- **Pre-fetch answers on question cue:** starts the answer in the background when a question is detected, so ⌃⌥A shows it almost instantly. Uses credits on every detected question; unused prefetches are cancelled and still count toward the daily cap.
- **Warm the cache at launch:** preloads your profile and instructions into Claude's cache so the first answer is faster (~1¢ per launch, plus cheap keep-alives while idle).
- **Apple speech engine** (`[stt] engine = "apple"` in config.toml): macOS 26's on-device streaming recognizer gets text ready ~4x sooner (≈0.4-0.9 s vs 1.8-2.6 s after someone stops), but made 2-4x more errors on technical terms in tests (≈10% vs 2.5% word error). Good for low-jargon calls; whisper stays the default.

## Invisible overlay (optional)

Set `[overlay] enabled = true` in `config.toml` to get a floating Aside panel that sits on top of everything (including Zoom) but is **excluded from screen capture**. Tested on this Mac (macOS 26.6): 0 pixels of it appear in `screencapture`, ScreenCaptureKit screenshots, or a continuous ScreenCaptureKit stream (what Zoom/Meet use), while an unprotected control window shows fully.

- ⌃⌥H shows/hides it. Drag by the strip at the top; resize from the edges; it remembers where you put it.
- It doesn't steal focus from Zoom when it appears; click its text box to type.
- **Verify once with your own setup before relying on it:** start a Zoom meeting alone, share your screen, start a local recording, show the overlay, then watch the recording.

## Checking setup and logs

- Menu-bar icon → **Check Setup…** checks permissions, the helper, microphone, system audio, the Whisper model, your API key and profile, and prints a fix for anything missing. It never calls the API. (`./run.sh --selftest` does the same for your terminal app.)
- Menu-bar icon → **Open Log** shows what Aside printed (`~/Library/Logs/Aside/aside.log`; the run before is `aside.previous.log`).
- **`Aside.command`** (double-click in Finder) starts Aside in a Terminal window, the old way.
- Tests: `uv run --group dev pytest -q` (no network). See `docs/TESTING.md`.

## Config file

`config.toml` (created on first run; the Settings panel overrides the keys it covers):
- `screen.capture_display` — which monitor to screenshot (1 = main). Run `helper/.build/release/aside-helper displays` to list them.
- `llm.model` — default `claude-sonnet-5-5`. `llm.effort` — `low` is fastest; raise to `medium` if answers feel shallow. `llm.thinking = "off"` for maximum speed.
- `audio.system_apps` — e.g. `["us.zoom.xos"]` to capture only Zoom's audio (ignores music/notifications).

The answer style lives in `prompts/system.md`. Edit it any time; changes apply on the next hotkey press, no restart needed.

## Cost

Transcription is local and free. Each hotkey press costs roughly 1–2¢ on Sonnet 5.5 (screenshot + transcript in, short answer out); the running total shows in the status bar. The $100 monthly Max credit covers a few hundred hours of normal use.

Test without spending credits: `ASIDE_FAKE_LLM=1 ./run.sh` returns a canned answer.

## Evals

`evals/` holds a test set of 57 engineering and coding-interview scenarios (scripted transcripts, on-screen problems, follow-up chains, Python answers executed against hidden tests) and an Opus-graded scorer. Results and the prompt comparison are in `evals/report.md`. The current `prompts/system.md` is candidate v6 (v4 plus length, resume-honesty and timeline rules), run at `effort = "medium"`; the original is `evals/prompt_candidates/v1.md`. Re-run after changing the prompt with `evals/run_all.sh` (costs a few dollars of API credit).

`evals/replay.py` runs **audio** through the full pipeline (VAD → whisper → simulated Ask presses chosen by Haiku → answers), then `evals/score_replay.py` grades it (WER, question detection, correctness, glanceability, and any claim about you not supported by `profile/`). Give it two aligned tracks (`--them them.wav --me me.wav`) or any single recording (`--audio interview.mp4`, all treated as the other side). Runs that involve your profile write to `evals/private/` (gitignored).

## Privacy note

Audio never leaves your Mac — only the transcribed text and the screenshot go to Claude when you press a hotkey. Transcribing a call can count as recording in some places (all-party-consent states), so mention it when that matters, or set `audio.mic = false` / pause **Them** and use screen-only mode.
