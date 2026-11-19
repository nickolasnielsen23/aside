"""Transcription engine bench: WER + end-of-utterance -> final-text latency. No LLM / network calls.
  python evals/stt_bench.py apple   --scenario aero [--max-seconds N]
  python evals/stt_bench.py whisper --scenario aero [--end-silence-ms 700] [--tracks them,me]
Reads evals/private/audio/<scenario>/{them,me}.wav + timeline.json, writes evals/private/stt_bench/<tag>.json
(transcripts included, so keep it under private/).
apple: real-time (1x) feed into `aside-helper stt` (them+me concurrently, as in the app); wall-clock latency.
whisper: Segmenter on audio-time; each closed utterance transcribed for real by STT.transcribe_pcm on one
worker (them+me share it); start = max(close time, worker free) and measured call duration -> simulated real time."""
import argparse, ast, asyncio, json, subprocess, sys, time, types
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "evals" / "private" / "stt_bench"

def _load_wer():  # reuse score_replay.py's WER (the script itself runs argparse at import, so lift the defs)
    src = (ROOT / "evals" / "score_replay.py").read_text()
    keep = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name in ("norm_words", "wer")]
    ns = {"re": __import__("re")}
    exec(compile(ast.Module(keep, []), "score_replay_wer", "exec"), ns)
    return ns["wer"]
wer = _load_wer()

def load_pcm(path):
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-ar", "16000", "-ac", "1", "-f", "s16le", "-"],
                          check=True, capture_output=True).stdout

def pct(v, q):
    v = sorted(v); return v[min(len(v) - 1, int(round(q * (len(v) - 1))))] if v else None

def summarize(lat):
    return {"n": len(lat), "p50": round(pct(lat, .5), 2) if lat else None, "p90": round(pct(lat, .9), 2) if lat else None,
            "mean": round(sum(lat) / len(lat), 2) if lat else None}

async def apple_track(pcm, source, max_s, results, extra):
    HELPER = ROOT / "helper" / ".build" / "release" / "aside-helper"
    p = await asyncio.create_subprocess_exec(str(HELPER), "stt", *extra, stdin=asyncio.subprocess.PIPE,
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    ready = asyncio.Event(); finals = []; vols = []
    async def rd():
        while True:
            l = await p.stdout.readline()
            if not l: return
            m = json.loads(l)
            if m["type"] == "ready": ready.set()
            elif m["type"] in ("final", "volatile"):
                m["wall"] = time.time()
                (finals if m["type"] == "final" else vols).append(m)
    rt = asyncio.create_task(rd())
    await asyncio.wait_for(ready.wait(), 120)
    n = len(pcm) if not max_s else int(max_s * 32000)
    CH = 960
    t0 = time.time(); i = 0
    while i < n:
        target = t0 + i / 32000
        d = target - time.time()
        if d > 0: await asyncio.sleep(d)
        p.stdin.write(pcm[i:i + CH]); i += CH
        await p.stdin.drain()
    await asyncio.sleep(0.3)
    p.stdin.close()
    try: await asyncio.wait_for(rt, 20)
    except asyncio.TimeoutError: pass
    import re
    nz = lambda x: re.sub(r"[^a-z0-9 ]", "", x.lower())
    for m in finals:
        m["rel"] = m["wall"] - t0   # wall seconds after audio-time 0
        tail = nz(m["text"]).split()[-3:]
        same = [v for v in vols if abs(v["start"] - m["start"]) < 0.06 and nz(v["text"]).split()[-len(tail):] == tail]
        m["vol_rel"] = (min(v["wall"] for v in same) - t0) if same else m["rel"]  # first time text ending in the final's last 3 words was visible (volatile)
    results[source] = finals
    results[source + "_vol"] = [{k: m[k] for k in ("text", "start", "wall")} for m in vols]

def turn_latencies(turns, speaker, finals, key):
    """latency per turn = time the final text covering the turn's end became available - turn end."""
    lat = []
    for t in turns:
        if t["speaker"] != speaker: continue
        cands = [f for f in finals if f["end"] >= t["end"] - 0.8 and f["start"] < t["end"]]
        if not cands: continue
        f = min(cands, key=lambda f: f["end"])
        lat.append(f[key] - t["end"])
    return lat

async def run_apple(sc, a):
    d = ROOT / "evals/private/audio" / sc
    tl = json.load(open(d / "timeline.json")); turns = tl["turns"]
    tracks = {s: load_pcm(d / f"{s}.wav") for s in ("them", "me")}
    res = {}
    await asyncio.gather(*[apple_track(tracks[s], s, a.max_seconds, res, a.helper_args.split() + [x for t in (open(a.terms).read().split("\n") if a.terms else []) if t for x in ("--term", t)]) for s in tracks])
    out = {"engine": "apple", "scenario": sc, "wer": {}, "latency": {}}
    for s in ("them", "me"):
        fin = res[s]
        ref = " ".join(t["text"] for t in turns if t["speaker"] == s and (not a.max_seconds or t["end"] < a.max_seconds))
        hyp = " ".join(f["text"] for f in fin)
        w, n = wer(ref, hyp); out["wer"][s] = {"wer": round(w, 4), "ref_words": n, "finals": len(fin)}
        tt = [t for t in turns if not a.max_seconds or t["end"] < a.max_seconds - 1]
        lat = turn_latencies(tt, s, fin, "rel")
        out["latency"][s] = summarize(lat); out["latency"][s]["lat"] = [round(x, 2) for x in lat]
        lv = turn_latencies(tt, s, fin, "vol_rel")
        out["latency_volatile"] = out.get("latency_volatile", {}); out["latency_volatile"][s] = summarize(lv)
        out[s + "_text"] = hyp
        out[s + "_finals"] = [{k: f[k] for k in ("text", "start", "end", "rel", "vol_rel")} for f in fin]
    return out

async def run_whisper(sc, a):
    from aside import audio as A
    from aside.config import load_config
    from aside.stt import STT
    CLOCK = [0.0]
    A.time = types.SimpleNamespace(time=lambda: CLOCK[0])
    A.END_SILENCE_FRAMES = max(1, round(a.end_silence_ms / A.FRAME_MS))
    d = ROOT / "evals/private/audio" / sc
    tl = json.load(open(d / "timeline.json")); turns = tl["turns"]
    names = a.tracks.split(",")
    tracks = {s: load_pcm(d / f"{s}.wav") for s in names}
    n = max(len(v) for v in tracks.values())
    if a.max_seconds: n = min(n, int(a.max_seconds * 32000))
    for k in tracks: tracks[k] = tracks[k][:n].ljust(n, b"\0")
    segs = {"them": A.Segmenter(2), "me": A.Segmenter(3)}
    stt = STT(load_config(), asyncio.Queue(), None, None, lambda ok: None)
    await stt.warm()
    events = []   # (audio-time closed, source, pcm, start_ts)
    FR = A.FRAME_BYTES
    for i in range(0, n - FR + 1, FR):
        CLOCK[0] = i / 32000
        for s in names:
            for pcm, ts in segs[s].feed(tracks[s][i:i + FR]):
                events.append((CLOCK[0] + FR / 32000, s, pcm, ts))
    for s in names:
        for pcm, ts in segs[s].flush(): events.append((n / 32000, s, pcm, CLOCK[0]))
    events.sort(key=lambda e: e[0])
    free = 0.0; utts = []
    for closed, s, pcm, ts in events:
        start = max(closed, free)
        t0 = time.time(); text = await stt.transcribe_pcm(pcm); dur = time.time() - t0
        free = start + dur
        utts.append({"speaker": s, "start": ts, "end": ts + len(pcm) / 32000, "closed": closed, "done": free, "dur": dur, "text": text})
    out = {"engine": "whisper", "scenario": sc, "end_silence_ms": a.end_silence_ms, "wer": {}, "latency": {}, "splits": {}}
    for s in names:
        us = [u for u in utts if u["speaker"] == s]
        ref = " ".join(t["text"] for t in turns if t["speaker"] == s and (not a.max_seconds or t["end"] < a.max_seconds))
        hyp = " ".join(u["text"] for u in us if u["text"])
        w, nn = wer(ref, hyp); out["wer"][s] = {"wer": round(w, 4), "ref_words": nn, "utterances": len(us)}
        lat = turn_latencies([t for t in turns if not a.max_seconds or t["end"] < a.max_seconds - 1], s, us, "done")
        out["latency"][s] = summarize(lat); out["latency"][s]["lat"] = [round(x, 2) for x in lat]
        split = 0
        for t in turns:
            if t["speaker"] != s: continue
            ov = [u for u in us if min(u["end"], t["end"]) - max(u["start"], t["start"]) > 0.4]
            if len(ov) > 1: split += 1
        out["splits"][s] = split
        out[s + "_text"] = hyp
    out["whisper_call_s"] = summarize([u["dur"] for u in utts])
    return out

ap = argparse.ArgumentParser()
ap.add_argument("engine", choices=["apple", "whisper"]); ap.add_argument("--scenario", required=True)
ap.add_argument("--max-seconds", type=float, default=0); ap.add_argument("--end-silence-ms", type=int, default=700)
ap.add_argument("--helper-args", default=""); ap.add_argument("--terms", default=""); ap.add_argument("--tracks", default="them,me"); ap.add_argument("--tag", default="")
a = ap.parse_args()
OUT.mkdir(parents=True, exist_ok=True)
res = asyncio.run(run_apple(a.scenario, a) if a.engine == "apple" else run_whisper(a.scenario, a))
tag = a.tag or (f"{a.engine}_{a.scenario}" + (f"_es{a.end_silence_ms}" if a.engine == "whisper" else ""))
json.dump(res, open(OUT / f"{tag}.json", "w"), indent=1)
print(tag, json.dumps({k: res[k] for k in ("wer", "latency", "splits") if k in res}, default=lambda x: x)[:1500].replace(
    '"lat":', '"_":') if False else tag, {s: {"wer": res["wer"][s]["wer"], "lat": {k: v for k, v in res["latency"][s].items() if k != "lat"}} for s in res["wer"]}, res.get("splits", ""), res.get("latency_volatile", ""))
