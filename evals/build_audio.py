"""Render an interview script (turns of {speaker,text}) to time-aligned 16 kHz mono WAV tracks.
Usage: python evals/build_audio.py evals/private/scripts/aero.json --out evals/private/audio/aero
Writes them.wav, me.wav, mixed.wav, timeline.json (start/end per turn + ground-truth asks)."""
import argparse, json, random, subprocess, tempfile, wave
from pathlib import Path
import numpy as np
SR = 16000
ap = argparse.ArgumentParser(); ap.add_argument("script"); ap.add_argument("--out", required=True)
ap.add_argument("--rate", type=int, default=170); ap.add_argument("--seed", type=int, default=7)
a = ap.parse_args()
sc = json.load(open(a.script)); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
rng = random.Random(a.seed)
voices = {"them": sc["voice_them"], "me": sc["voice_me"]}

def render(text, voice, tmp):
    aiff = Path(tmp) / "x.aiff"; wav = Path(tmp) / "x.wav"
    subprocess.run(["say", "-v", voice, "-r", str(a.rate), "-o", str(aiff), text], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(aiff), "-ar", str(SR), "-ac", "1", "-sample_fmt", "s16", str(wav)], check=True)
    with wave.open(str(wav)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)

segs, t, timeline = [], 1.0, []
with tempfile.TemporaryDirectory() as tmp:
    for i, turn in enumerate(sc["turns"]):
        pcm = render(turn["text"], voices[turn["speaker"]], tmp)
        dur = len(pcm) / SR
        segs.append((turn["speaker"], t, pcm))
        timeline.append({"idx": i, **turn, "start": round(t, 2), "end": round(t + dur, 2)})
        t += dur + rng.uniform(0.6, 1.2)
total = int((t + 1.5) * SR)
tracks = {k: np.zeros(total, dtype=np.int16) for k in ("them", "me")}
for sp, st, pcm in segs:
    s = int(st * SR); tracks[sp][s:s + len(pcm)] = pcm
def save(name, x):
    with wave.open(str(out / name), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(x.astype(np.int16).tobytes())
save("them.wav", tracks["them"]); save("me.wav", tracks["me"])
save("mixed.wav", np.clip(tracks["them"].astype(np.int32) + tracks["me"], -32768, 32767))
json.dump({"name": sc["name"], "duration": round(total / SR, 1), "turns": timeline,
           "ground_truth_ask_idx": [x["idx"] for x in timeline if x.get("ask")]}, open(out / "timeline.json", "w"), indent=1)
print(sc["name"], "duration %.1fs" % (total / SR))
