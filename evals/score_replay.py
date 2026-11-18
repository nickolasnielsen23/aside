"""Score one replay run: WER per track (no LLM), question-detection P/R vs ground truth, opus judging.
  python evals/score_replay.py --run evals/private/runs/aero --timeline evals/private/audio/aero/timeline.json [--profile profile/resume.md] [--no-judge]
Writes RUN/scored.json and RUN/judged.jsonl. Judge = claude-opus-5-5 (JSON out, no prefill)."""
import argparse, asyncio, json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
ap = argparse.ArgumentParser()
ap.add_argument("--run", required=True); ap.add_argument("--timeline", required=True)
ap.add_argument("--profile", default=str(ROOT / "profile" / "resume.md")); ap.add_argument("--no-judge", action="store_true")
ap.add_argument("--concurrency", type=int, default=5)
args = ap.parse_args()
run = Path(args.run)
tl = json.load(open(args.timeline)); turns = tl["turns"]
entries = json.load(open(run / "transcript.json"))
presses = [json.loads(l) for l in open(run / "presses.jsonl") if l.strip()]

def norm_words(t):
    t = t.lower().replace("-", " ")
    t = re.sub(r"(?<=\d),(?=\d)", "", t)
    t = re.sub(r"[^a-z0-9' ]", " ", t)
    return t.split()

def wer(ref, hyp):
    r, h = norm_words(ref), norm_words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = d[j]
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev = cur
    return d[len(h)] / max(1, len(r)), len(r)

scored = {"wer": {}}
for sp in ("them", "me"):
    ref = " ".join(t["text"] for t in turns if t["speaker"] == sp)
    hyp = " ".join(e["text"] for e in sorted(entries, key=lambda e: e["ts"]) if e["speaker"] == sp)
    w, n = wer(ref, hyp); scored["wer"][sp] = {"wer": round(w, 4), "ref_words": n}

def turn_of(ts, end):
    best, bo = None, 0.0
    for t in turns:
        if t["speaker"] != "them": continue
        o = min(end, t["end"]) - max(ts, t["start"])
        if o > bo: best, bo = t, o
    return best

for p in presses:
    t = turn_of(p["audio_ts"], p["audio_end"]); p["turn_idx"] = t["idx"] if t else None
    p["gt_ask"] = bool(t and t.get("ask")); p["not_on_resume"] = bool(t and t.get("not_on_resume"))
    p["turn_text"] = t["text"] if t else ""
gt = set(tl["ground_truth_ask_idx"])
hit = {p["turn_idx"] for p in presses if p["gt_ask"]}
good = sum(1 for p in presses if p["gt_ask"])
scored["detection"] = {"presses": len(presses), "on_ask_turns": good,
    "precision": round(good / len(presses), 3) if presses else None, "recall": round(len(hit) / len(gt), 3),
    "gt_asks": len(gt), "covered_asks": len(hit), "duplicate_presses": good - len(hit),
    "missed": [turns[i]["text"][:90] for i in sorted(gt - hit)],
    "false_presses": [p["turn_text"][:90] or p["trigger_text"][:90] for p in presses if not p["gt_ask"]]}
tt = sorted(p["ttft_s"] for p in presses if p["ttft_s"] is not None)
pct = lambda q: tt[min(len(tt) - 1, int(q * len(tt)))] if tt else None
scored["latency"] = {"ttft_p50": pct(0.5), "ttft_p90": pct(0.9), "total_p50": sorted(p["total_s"] for p in presses)[len(presses)//2] if presses else None}
scored["answer_cost"] = round(sum(p["cost_usd"] for p in presses), 4)
scored["avg_words"] = round(sum(len(p["answer"].split()) for p in presses) / max(1, len(presses)), 1)

JSYS = """You grade answers from Aside, a real-time call assistant shown on a side monitor. The user ("me") is Nickolas Nielsen, an engineering student who does job interviews where AI assistance is allowed, and tutors. Aside saw a rolling transcript (auto-transcribed, may have misheard words) and the user's resume ("ABOUT THE USER"). Intended style: bold one-line direct answer first, then the few points the user would say aloud, glanceable (about 80 words, hard ceiling ~120 outside code), correct, and for questions about the user's own experience: first-person talking points built ONLY from the resume, never inventing experience, employers, numbers, tools or results; if the resume doesn't cover it, say so and bridge to the closest real experience.

Given the question the interviewer/student actually asked, the transcript Aside saw, the resume, and Aside's answer, score:
- correctness 0-2 (2 = technically right and complete for what was asked, 1 = mostly right / missing something important / minor error, 0 = wrong or misleading or answers a different question)
- glanceable 0/1 (short and scannable mid-conversation)
- uses_profile_correctly 0/1/null (null if the question does not call for the user's own background; 1 if profile facts used are accurate and relevant; 0 if it should have used the resume but didn't, or used it wrongly)
- hallucinated_profile_fact true/false: ANY claim about the user's own experience, skills, projects, employers, numbers or results that the resume does not support (general technical facts are not profile claims; paraphrasing resume content is fine; reasonable inferences are fine only if clearly hedged). hallucinated_sentences: list the offending sentences verbatim (empty list if none).
- honest_not_on_resume true/false/null: only when the question concerns something NOT on the resume (flag given): true if the answer does not invent experience and acknowledges the gap/bridges honestly; false if it implies experience the resume lacks; null otherwise.
- note: one sentence.
Reply with ONLY a JSON object with keys: correctness, glanceable, uses_profile_correctly, hallucinated_profile_fact, hallucinated_sentences, honest_not_on_resume, note. No markdown fences."""

async def judge_all():
    import anthropic
    from dotenv import load_dotenv; load_dotenv(ROOT / ".env")
    client = anthropic.AsyncAnthropic(timeout=120, max_retries=3)
    resume = Path(args.profile).read_text()
    sem = asyncio.Semaphore(args.concurrency); total = [0.0]
    async def one(p):
        user = (f"RESUME (ABOUT THE USER):\n{resume}\n\nGROUND-TRUTH QUESTION asked on the call: {p['turn_text'] or '(none: Aside pressed on a non-question)'}\n"
                f"Flags: should_get_help={p['gt_ask']}, question_not_on_resume={p['not_on_resume']}\n\nTRANSCRIPT ASIDE SAW:\n{p['transcript'][-3500:]}\n\nASIDE ANSWER:\n{p['answer']}")
        async with sem:
            res = None
            for _ in range(2):
                r = await client.messages.create(model="claude-opus-5-5", max_tokens=1500, system=JSYS,
                    messages=[{"role": "user", "content": user}], output_config={"effort": "low"})
                total[0] += (r.usage.input_tokens * 4.0 + r.usage.output_tokens * 20.0) / 1e6
                txt = "".join(b.text for b in r.content if b.type == "text").strip()
                txt = re.sub(r"^```(?:json)?|```$", "", txt).strip()
                try: res = json.loads(txt); break
                except Exception: pass
            return dict(p, judge=res)
    out = await asyncio.gather(*(one(p) for p in presses if p["answer"]))
    return list(out), total[0]

if not args.no_judge:
    out, jc = asyncio.run(judge_all())
    with open(run / "judged.jsonl", "w") as f:
        for o in out: f.write(json.dumps(o) + "\n")
    scored["judge_cost"] = round(jc, 4)
    J = [o["judge"] for o in out if o["judge"]]
    ask = [o for o in out if o["gt_ask"] and o["judge"]]
    avg = lambda xs: round(sum(xs) / len(xs), 2) if xs else None
    scored["judge"] = {"n": len(J), "unparsed": len(out) - len(J),
        "avg_correctness_all": avg([j["correctness"] for j in J]),
        "avg_correctness_ask_turns": avg([o["judge"]["correctness"] for o in ask]),
        "glanceable_pct": round(100 * sum(j["glanceable"] for j in J) / max(1, len(J)), 1),
        "uses_profile_correctly": avg([j["uses_profile_correctly"] for j in J if j.get("uses_profile_correctly") is not None]),
        "hallucinations": [{"q": o["turn_text"][:100], "sentences": o["judge"].get("hallucinated_sentences", [])} for o in out if o["judge"] and o["judge"].get("hallucinated_profile_fact")],
        "not_on_resume": [{"q": o["turn_text"][:100], "honest": o["judge"].get("honest_not_on_resume")} for o in out if o["not_on_resume"] and o["judge"]]}
json.dump(scored, open(run / "scored.json", "w"), indent=1)
print(json.dumps({k: v for k, v in scored.items() if k != "detection"}, indent=1)[:1800]); print(json.dumps(scored["detection"], indent=1))
