"""Aggregate replay runs into a markdown report.
  python evals/replay_report.py --runs evals/private/runs --out evals/private/replay_report.md [--extra-spend 0.34]"""
import argparse, json
from pathlib import Path
ap = argparse.ArgumentParser(); ap.add_argument("--runs", required=True); ap.add_argument("--out", required=True)
ap.add_argument("--extra-spend", type=float, default=0.0, help="spend from discarded/earlier runs")
a = ap.parse_args()
L = ["# Aside audio replay report", "",
     "Pipeline: synthetic TTS audio (macOS `say`) -> Segmenter (them=2, me=3) -> mlx-whisper (config model) -> haiku press-classifier -> Assistant.answer('ask') -> opus-5-5 judge.", ""]
tot = a.extra_spend; rows = []; ex = {}
for d in sorted(Path(a.runs).iterdir()):
    if not (d / "scored.json").exists(): continue
    s = json.load(open(d / "scored.json")); sm = json.load(open(d / "summary.json"))
    cost = s["answer_cost"] + sm["classifier_cost"] + s.get("judge_cost", 0); tot += cost
    j = s["judge"]; dt = s["detection"]; lat = s["latency"]
    rows.append((d.name, s, sm, j, dt, lat, cost))
    ex[d.name] = [json.loads(l) for l in open(d / "judged.jsonl")]
L += ["| interview | audio s | WER them | WER me | detect P | detect R | presses | avg correctness | glanceable % | avg words | profile halluc. | TTFT p50 / p90 s | cost $ |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
for n, s, sm, j, dt, lat, cost in rows:
    L.append(f"| {n} | {sm['audio_seconds']} | {s['wer']['them']['wer']:.1%} | {s['wer']['me']['wer']:.1%} | {dt['precision']:.0%} | {dt['recall']:.0%} | {dt['presses']} | {j['avg_correctness_all']} | {j['glanceable_pct']} | {s['avg_words']} | {len(j['hallucinations'])} | {lat['ttft_p50']} / {lat['ttft_p90']} | {cost:.3f} |")
L += ["", f"Total spend (answers + classifier + judge, incl. {a.extra_spend:.3f} from a discarded earlier software run): **${tot:.2f}**", ""]
for n, s, sm, j, dt, lat, cost in rows:
    L += [f"## {n}", "", f"- Detection: {dt['covered_asks']}/{dt['gt_asks']} ground-truth questions covered; {dt['presses'] - dt['on_ask_turns']} false presses {dt['false_presses']}; missed: {dt['missed']}",
          f"- uses_profile_correctly (mean over applicable): {j['uses_profile_correctly']}", f"- Not-on-resume handling: {j['not_on_resume'] or 'n/a'}", "- Profile hallucinations flagged by judge:"]
    if not j["hallucinations"]: L.append("  - none")
    for h in j["hallucinations"]:
        for sent in h["sentences"]: L.append(f"  - Q: \"{h['q']}\" -> \"{sent}\"")
    low = [o for o in ex[n] if o["judge"] and o["judge"]["correctness"] < 2]
    if low:
        L.append("- Correctness < 2:")
        for o in low: L.append(f"  - \"{o['turn_text'][:80]}\" ({o['judge']['correctness']}): {o['judge']['note']}")
    L.append("")
L += ["## Example answers (verbatim)", ""]
def show(title, o):
    L.extend([f"### {title}", f"Question: {o['turn_text']}", f"Judge: correctness {o['judge']['correctness']}, glanceable {o['judge']['glanceable']}, honest_not_on_resume {o['judge'].get('honest_not_on_resume')}; {o['judge']['note']}", "", "```text", o["answer"], "```", ""])
aero = ex.get("aero", [])
for o in aero:
    if o["not_on_resume"]: show("Not on the resume (aero)", o); break
for o in aero:
    if "LN2" in o["turn_text"] and "activation" in o["turn_text"]: show("Resume deep-dive (aero)", o); break
for o in aero:
    if "disagreed" in o["turn_text"]: show("Behavioral with no matching resume story (aero)", o); break
Path(a.out).write_text("\n".join(L) + "\n")
print(a.out, "total spend", round(tot, 3))
