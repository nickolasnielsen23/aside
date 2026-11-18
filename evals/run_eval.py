"""Run Aside's Assistant over a question set.  Usage:
  .venv/bin/python evals/run_eval.py --name v1 [--prompt evals/prompt_candidates/v1.md] [--questions evals/questions.jsonl]
Context: aside.llm.CONTEXT_PATH is pointed at a nonexistent temp path (isolates user's context.md).
Items with a "context" field get it injected per-Assistant-instance (get_context override) so concurrent items don't race.
"""
import argparse, asyncio, json, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(HERE))

ap = argparse.ArgumentParser()
ap.add_argument("--name", required=True); ap.add_argument("--prompt"); ap.add_argument("--questions", default=str(HERE / "questions.jsonl"))
ap.add_argument("--with-profile", action="store_true", help="include profile/ (write results somewhere private)"); ap.add_argument("--effort", help="override llm.effort from config.toml"); ap.add_argument("--concurrency", type=int, default=4); ap.add_argument("--only", help="comma list of ids")
args = ap.parse_args()

import aside.llm as llm   # noqa: E402
llm.CONTEXT_PATH = Path(tempfile.mkdtemp()) / "no_context.md"
# Leave profile/ (the user's resume) out unless asked: keeps runs comparable and results shareable.
if not args.with_profile:
    llm.PROFILE_DIR = Path(tempfile.mkdtemp()) / "no_profile"
if args.prompt: llm.PROMPT_PATH = Path(args.prompt).resolve()
from aside.config import load_config  # noqa: E402
from codeexec import run_tests        # noqa: E402
cfg = load_config()
if args.effort: cfg["llm"]["effort"] = args.effort

async def one_turn(a, mode, transcript, image, typed):
    for attempt in (0, 1):
        t0 = time.perf_counter(); ttft = None; text = []; usage = {}; err = None
        try:
            async for kind, p in a.answer(mode, transcript, image, typed):
                if kind == "delta":
                    if ttft is None: ttft = time.perf_counter() - t0
                    text.append(p)
                else: usage = p
        except Exception as e:
            err = str(e) or type(e).__name__
            if attempt == 0 and ("Rate limited" in err or "429" in err or "overloaded" in err.lower()):
                await asyncio.sleep(20); continue
        break
    return dict(answer="".join(text), ttft=ttft, total=time.perf_counter() - t0, error=err,
                input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"),
                cost_usd=usage.get("cost_usd", 0.0), stop_reason=usage.get("stop_reason"), model=usage.get("model"))

async def run_item(q, sem, fout):
    async with sem:
        a = llm.Assistant(cfg)
        if q.get("context"):
            ctx = q["context"]; a.get_context = lambda: ctx
        image = (HERE / q["image"]).read_bytes() if q.get("image") else None
        turns = [dict(mode=q["mode"], transcript=q["transcript"], typed=q.get("typed"), image=image)]
        tr = q["transcript"]
        for f in q.get("followups", []):
            tr = (tr + "\n" + f["transcript_add"]).strip() if f.get("transcript_add") else tr
            turns.append(dict(mode=f["mode"], transcript=tr, typed=f.get("typed"),
                              image=None if f["mode"] == "deeper" else image))
        for i, t in enumerate(turns):
            r = await one_turn(a, t["mode"], t["transcript"], t["image"], t["typed"])
            row = dict(id=q["id"], turn=i, key=f'{q["id"]}#{i}', category=q["category"], mode=t["mode"], typed=t["typed"],
                       transcript=t["transcript"], **r)
            tests = q.get("tests") if i == 0 else (q["followups"][i-1].get("tests"))
            if tests and not r["error"]:
                row["exec"] = run_tests(r["answer"], tests)
            fout.write(json.dumps(row) + "\n"); fout.flush()
            if r["error"]: break
        print("done", q["id"], flush=True)

async def main():
    qs = [json.loads(l) for l in open(args.questions) if l.strip()]
    if args.only: qs = [q for q in qs if q["id"] in args.only.split(",")]
    out = HERE / "results" / f"{args.name}.jsonl"
    sem = asyncio.Semaphore(args.concurrency)
    with open(out, "w") as fout:
        await asyncio.gather(*(run_item(q, sem, fout) for q in qs))
    rows = [json.loads(l) for l in open(out)]
    print("rows", len(rows), "errors", sum(1 for r in rows if r["error"]), "cost", round(sum(r["cost_usd"] or 0 for r in rows), 4))

asyncio.run(main())
