# Testing Aside

None of this calls the Claude API or touches the network.

## Unit tests

```
uv run --group dev pytest -q
```

Covers the VAD segmenter (utterance boundaries, minimum speech, >15 s split at the quietest
frame, flush), `collapse_repeats` and `build_glossary`, `Transcript`, screen downscaling
(`screencapture` is stubbed), and `Assistant` request building against a stub Anthropic client
(system blocks, profile/context, memory digest, effort/thinking/fallback params, cost math,
refusals, error mapping). Partial transcription (`tests/test_partials.py`) runs against a fake whisper. Apple engine plumbing (`tests/test_apple_stt.py`) runs against a fake helper script. Takes about a second. Tests use synthetic tones (webrtcvad treats
them as speech), so no audio devices or `say` are needed.

## Self-test

```
./run.sh --selftest        # or: uv run python -m aside.selftest
```

Prints a checklist (dependencies, helper binary, displays, screen capture, microphone, system
audio, whisper cache, API key present, profile files, config) with a one-line fix for each
failure. It never calls the API and never prints the key. Exit code 0 when all critical checks
pass. It is safe to run while Aside is running.

## Launcher

Double-click `Aside.command` in Finder. It runs `./run.sh` from the repo folder and keeps the
Terminal window open when Aside exits. Grant Screen Recording and Microphone permission to
Terminal the first time.

## Transcription bench (WER + latency, no API calls)

```
uv run python evals/stt_bench.py apple   --scenario aero          # real-time feed into `aside-helper stt`
uv run python evals/stt_bench.py whisper --scenario aero --end-silence-ms 500 --tracks them
```

Uses the gitignored `evals/private/audio/<scenario>/{them,me}.wav` + `timeline.json`; results (including
transcripts) land in `evals/private/stt_bench/`. Latency is end of each timeline turn to the moment its final
text is available (apple also reports when the same text first showed as volatile). Whisper shares the GPU with
a running Aside, so its numbers are noisy; the whisper side is simulated real time (measured call durations on a
single worker).

## Aside.app (menu-bar launcher)

- Build and install: `./scripts/build-app.sh` (installs `~/Applications/Aside.app`; a no-op if nothing changed).
- Start without spending credits: `open --env ASIDE_FAKE_LLM=1 ~/Applications/Aside.app`.
- Check it's up: `curl -s http://127.0.0.1:8765/status`.
- See the menu without clicking it: add `--env ASIDE_APP_MENU_DUMP=/path/menu.txt`; the app rewrites that file with the menu items on every poll.
- Stop: `osascript -e 'quit app "Aside"'` (same path as Quit Aside in the menu). Everything (uv, python, helpers) should be gone within a few seconds: `pgrep -fl "Aside.app|aside-helper|python -m aside"`.
- Log: `~/Library/Logs/Aside/aside.log`.
