"""Replay recorded audio through Aside's real pipeline in audio-time and record what Aside would answer.

  python evals/replay.py --them them.wav [--me me.wav] [--audio mixed.mp4] --out DIR

Pipeline: aside.audio.Segmenter (them=2, me=3, as AudioManager) -> aside.stt.STT.transcribe_pcm ->
transcript -> after each finished "them" utterance a haiku classifier decides whether the user would
press Ask -> aside.llm.Assistant.answer("ask", last N seconds of transcript, None); one Assistant per run.
Outputs: DIR/transcript.json, DIR/presses.jsonl (answers), DIR/decisions.jsonl (classifier log), DIR/summary.json.
Audio-time: Segmenter's time.time() is patched to the audio clock, so timestamps are audio seconds.
Does not touch the running Aside server/helper."""
import argparse, asyncio, json, re, subprocess, sys, time, types
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("--them"); ap.add_argument("--me"); ap.add_argument("--audio", help="single mixed file (any ffmpeg format), treated as 'them'")
ap.add_argument("--out", required=True); ap.add_argument("--max-seconds", type=float, default=0)
ap.add_argument("--classifier-model", default="claude-haiku-5-5")
args = ap.parse_args()
if not (args.them or args.audio):
    ap.error("need --them or --audio")

from aside import audio as A
from aside.config import load_config
from aside.stt import STT
from aside.llm import Assistant, PRICES

# audio-time clock for Segmenter's start_ts
CLOCK = [0.0]
A.time = types.SimpleNamespace(time=lambda: CLOCK[0])

def load_pcm(path: str) -> bytes:
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-ar", "16000", "-ac", "1", "-f", "s16le", "-"],
                          check=True, capture_output=True).stdout

CLASSIFIER_SYS = """You watch a live call transcript on behalf of "me", a student who tutors and does job interviews where AI assistance is allowed. Lines tagged [them] are the other person (interviewer or student); [me] is the user. An assistant shows the user a short answer when they press an Ask button.
Decide whether, right after the LAST line, the user would press Ask: the other person has just asked a question or posed a problem that the user must now answer or solve (including technical, resume/background, behavioral, coding, or "wait, why?" follow-ups), and it is not already answered by a later [me] line. Do NOT press for greetings, small talk, filler or encouragement ("go on", "take your time", "good"), statements/feedback with no question, or partial sentences that clearly continue. If a line says "(you already pressed Ask here)", do not press again for that same question.
Reply with ONLY JSON: {"press": true|false, "question": "<the question to answer in one short sentence, or empty>"}"""

async def main():
    import anthropic
    cfg = load_config()
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    tracks = {}
    if args.audio: tracks["them"] = load_pcm(args.audio)
    else:
        tracks["them"] = load_pcm(args.them)
        if args.me: tracks["me"] = load_pcm(args.me)
    n = max(len(v) for v in tracks.values())
    if args.max_seconds: n = min(n, int(args.max_seconds * 32000))
    for k in tracks: tracks[k] = tracks[k][:n].ljust(n, b"\0")
    segs = {"them": A.Segmenter(2), "me": A.Segmenter(3)}  # same aggressiveness as AudioManager

    stt = STT(cfg, asyncio.Queue(), None, None, lambda ok: None)
    t0 = time.time(); await stt.warm(); print(f"whisper warm {time.time()-t0:.1f}s", flush=True)

    # 1) segment both tracks in lockstep -> events ordered by the audio time they become available
    events = []
    fb = A.FRAME_BYTES
    for off in range(0, n - fb + 1, fb):
        CLOCK[0] = off / 32000.0
        now = (off + fb) / 32000.0
        for sp, seg in segs.items():
            if sp not in tracks: continue
            for pcm, ts in seg.feed(tracks[sp][off:off + fb]):
                events.append((now, sp, pcm, ts))
    now = n / 32000.0
    for sp, seg in segs.items():
        if sp in tracks:
            for pcm, ts in seg.flush(): events.append((now, sp, pcm, ts))
    events.sort(key=lambda e: e[0])
    print(f"{len(events)} utterances", flush=True)

    # 2) replay events in order
    client = anthropic.AsyncAnthropic(timeout=90.0, max_retries=2)
    asst = Assistant(cfg); window = float(cfg["llm"].get("transcript_seconds", 300))
    entries, decisions, cls_cost, answer_cost = [], [], 0.0, 0.0
    marks = set()  # entry indices after which Ask was pressed
    pf = open(out / "presses.jsonl", "w"); df = open(out / "decisions.jsonl", "w")
    p_in, p_out, _ = PRICES[args.classifier_model]

    def view(now_t, upto=None, last=None):
        items = sorted((i for i, e in enumerate(entries) if e["ts"] >= now_t - window), key=lambda i: entries[i]["ts"])
        lines = [f"[{entries[i]['speaker']}] {entries[i]['text']}" for i in items]
        return items, lines

    for now_t, sp, pcm, ts in events:
        text = await stt.transcribe_pcm(pcm)
        if not text: continue
        e = {"speaker": sp, "text": text, "ts": round(ts, 2), "end": round(ts + len(pcm) / 32000, 2), "ready": round(now_t, 2)}
        entries.append(e)
        if sp != "them": continue
        # would the user press Ask now?
        idx, _ = view(now_t)
        last6 = idx[-6:]
        txt = "\n".join(f"[{entries[i]['speaker']}] {entries[i]['text']}" + ("\n(you already pressed Ask here)" if i in marks else "") for i in last6)
        d = {"press": False, "question": ""}
        for attempt in (0, 1):  # one retry if the reply has no parseable JSON
            try:
                r = await client.messages.create(model=args.classifier_model, max_tokens=300, system=CLASSIFIER_SYS,
                                                 messages=[{"role": "user", "content": "TRANSCRIPT (last lines):\n" + txt}])
                raw = "".join(b.text for b in r.content if b.type == "text").strip()
                cls_cost += (r.usage.input_tokens * p_in + r.usage.output_tokens * p_out) / 1e6
                d = json.loads(re.search(r"\{.*\}", raw, re.S).group(0)); d.pop("error", None); break
            except Exception as ex:
                d = {"press": False, "question": "", "error": str(ex)[:200], "raw": locals().get("raw", "")[:200]}
        d.update(entry=len(entries) - 1, ts=e["ts"], end=e["end"], text=text)
        df.write(json.dumps(d) + "\n"); df.flush()
        if not d.get("press"): continue
        marks.add(len(entries) - 1)
        tr = "\n".join(f"[{entries[i]['speaker']}] {entries[i]['text']}" for i in idx)
        t_start = time.time(); ttft = None; parts = []; done = {}
        try:
            async for kind, payload in asst.answer("ask", tr, None):
                if kind == "delta":
                    if ttft is None: ttft = time.time() - t_start
                    parts.append(payload)
                else: done = payload
            err = None
        except Exception as ex:
            err = str(ex)[:300]
        total = time.time() - t_start
        answer_cost += done.get("cost_usd", 0.0)
        row = {"entry": len(entries) - 1, "audio_ts": e["ts"], "audio_end": e["end"], "ready": e["ready"], "question": d.get("question", ""),
               "trigger_text": text, "answer": "".join(parts), "ttft_s": round(ttft, 2) if ttft else None, "total_s": round(total, 2),
               "cost_usd": done.get("cost_usd", 0.0), "model": done.get("model"), "stop": done.get("stop_reason"),
               "transcript": tr, "error": err}
        pf.write(json.dumps(row) + "\n"); pf.flush()
        print(f"[{e['ready']:6.1f}s] press ({ttft and round(ttft,1)}s) Q: {d.get('question','')[:80]}", flush=True)
    json.dump(entries, open(out / "transcript.json", "w"), indent=1)
    json.dump({"utterances": len(entries), "presses": len(marks), "classifier_cost": round(cls_cost, 5),
               "answer_cost": round(answer_cost, 5), "audio_seconds": round(n / 32000, 1)}, open(out / "summary.json", "w"), indent=1)
    print(f"done: {len(marks)} presses, answers ${answer_cost:.3f}, classifier ${cls_cost:.4f}")

asyncio.run(main())
