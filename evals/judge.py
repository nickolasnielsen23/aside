"""Grade a results file with claude-opus-5-5.  Usage: judge.py --name v1 [--questions evals/questions.jsonl]"""
import argparse, asyncio, json, re, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
ap = argparse.ArgumentParser(); ap.add_argument("--name", required=True)
ap.add_argument("--questions", default=str(HERE / "questions.jsonl")); ap.add_argument("--concurrency", type=int, default=6)
args = ap.parse_args()
from dotenv import load_dotenv; load_dotenv(HERE.parent / ".env")
import anthropic
client = anthropic.AsyncAnthropic(timeout=120, max_retries=3)
MODEL = "claude-opus-5-5"; PRICE = (4.0, 20.0)

QS = {}
for l in open(args.questions):
    if l.strip(): q = json.loads(l); QS[q["id"]] = q

BASE = """You are grading answers from Aside, a real-time call assistant shown on a side monitor while the user is in a live conversation (tutoring, interview, meeting). The user glances at it mid-conversation. The intended style: bold one-line direct answer first, then key equation/steps/bullets, glanceable (under ~120 words normally; DEEPER mode may be longer), math in LaTeX with units, code in fenced blocks. The transcript is auto-transcribed and may contain misheard words (the assistant should silently correct them).

Score:
- correctness 0-2 vs the key points AND your own knowledge (2 = correct and complete, 1 = mostly right but missing a key point or minor error, 0 = wrong or misleading)
- direct 0/1: first line answers the question directly
- glanceable 0/1: short and scannable enough to read mid-conversation (DEEPER/code answers may be longer but must stay scannable, no walls of text)
- formatting 0/1: math/units/code formatted correctly
- followup_aware: 0/1 if this is a follow-up turn (builds on the earlier answer instead of restarting or ignoring it), else null
"""
CODE = """- approach_line 0/1/null: states the approach in one line
- complexity 0/1/null: states time AND space complexity (null if not applicable)
- code_complete 0/1/null: code is complete, runnable and idiomatic (null if no code was warranted)
- edge_cases 0/1/null: mentions key edge cases (null if not applicable)
"""
TAIL = """Also: "note": one sentence; "wrong": true if anything stated is factually wrong, else false.
Reply with ONLY a JSON object with keys: correctness, direct, glanceable, formatting, followup_aware, %s note, wrong. No markdown fences, no other text."""

def build(row, q):
    is_code = q.get("code") or row["id"].startswith("cod")
    if row["turn"] == 0: kp = q["key_points"]; fu = False
    else: kp = q["followups"][row["turn"] - 1]["key_points"]; fu = True
    parts = []
    if q.get("context"): parts.append("SESSION CONTEXT given to the assistant: " + q["context"])
    parts.append(f"MODE: {row['mode']}" + (f" (typed: {row['typed']})" if row.get("typed") else "") + f"\nThis is a follow-up turn: {fu}")
    parts.append("TRANSCRIPT:\n" + row["transcript"])
    if q.get("screen_text"): parts.append("SCREENSHOT CONTENT (the assistant saw this as an image):\n" + q["screen_text"])
    parts.append("KEY POINTS a correct answer must contain:\n- " + "\n- ".join(kp))
    parts.append("ASSISTANT ANSWER:\n" + row["answer"])
    rub = BASE + (CODE if is_code else "") + TAIL % ("approach_line, complexity, code_complete, edge_cases, " if is_code else "")
    return rub, "\n\n".join(parts)

async def grade(row, sem):
    q = QS[row["id"]]
    sysmsg, user = build(row, q)
    async with sem:
        cost = 0.0; res = None
        for attempt in (0, 1):
            r = await client.messages.create(model=MODEL, max_tokens=1500, system=sysmsg,
                    messages=[{"role": "user", "content": user}], output_config={"effort": "low"})
            cost += (r.usage.input_tokens * PRICE[0] + r.usage.output_tokens * PRICE[1]) / 1e6
            txt = "".join(b.text for b in r.content if b.type == "text").strip()
            txt = re.sub(r"^```(?:json)?|```$", "", txt).strip()
            try: res = json.loads(txt); break
            except Exception: res = None
        return dict(row, judge=res, judge_cost=round(cost, 5))

async def main():
    rows = [json.loads(l) for l in open(HERE / "results" / f"{args.name}.jsonl")]
    rows = [r for r in rows if not r["error"]]
    sem = asyncio.Semaphore(args.concurrency)
    out = await asyncio.gather(*(grade(r, sem) for r in rows))
    with open(HERE / "results" / f"{args.name}.judged.jsonl", "w") as f:
        for o in sorted(out, key=lambda o: o["key"]): f.write(json.dumps(o) + "\n")
    print("judged", len(out), "unparsed", sum(1 for o in out if o["judge"] is None), "judge cost", round(sum(o["judge_cost"] for o in out), 4))
asyncio.run(main())
