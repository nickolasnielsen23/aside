"""Summaries from judged files. Usage: summarize.py name [name...]  (prints compact tables) ; importable helpers."""
import json, statistics as st, sys
from pathlib import Path
R = Path(__file__).parent / "results"
def load(name): return [json.loads(l) for l in open(R / f"{name}.judged.jsonl")]
def pct(xs, p):
    xs = sorted(x for x in xs if x is not None)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))] if xs else float("nan")
def avg(xs):
    xs = [x for x in xs if x is not None]; return sum(xs) / len(xs) if xs else float("nan")
def agg(rows):
    j = [r["judge"] for r in rows if r["judge"]]
    ex = [r["exec"] for r in rows if r.get("exec")]
    d = dict(n=len(rows), corr=avg([x["correctness"] for x in j]), direct=100*avg([x["direct"] for x in j]),
             glance=100*avg([x["glanceable"] for x in j]), fmt=100*avg([x["formatting"] for x in j]),
             fu=100*avg([x.get("followup_aware") for x in j]) if any(x.get("followup_aware") is not None for x in j) else float("nan"),
             p50=pct([r["ttft"] for r in rows], .5), p90=pct([r["ttft"] for r in rows], .9),
             cost=avg([r["cost_usd"] for r in rows]), spend=sum(r["cost_usd"] or 0 for r in rows),
             words=avg([len(r["answer"].split()) for r in rows]), tok=avg([r["output_tokens"] for r in rows]),
             wrong=sum(1 for x in j if x.get("wrong")), lt2=sum(1 for x in j if x["correctness"] < 2))
    if ex: d["pass1"] = 100 * sum(1 for e in ex if e["total"] and e["passed"] == e["total"]) / len(ex); d["nex"] = len(ex)
    for k in ("approach_line", "complexity", "code_complete", "edge_cases"):
        v = [x.get(k) for x in j if x.get(k) is not None]
        if v: d[k] = 100 * avg(v)
    return d
def by_cat(rows):
    cats = {}
    for r in rows: cats.setdefault(r["category"], []).append(r)
    return cats
if __name__ == "__main__":
    for name in sys.argv[1:]:
        rows = load(name); print("==", name, {k: round(v, 2) for k, v in agg(rows).items()})
        for c, rs in by_cat(rows).items(): print("  ", c, {k: round(v, 2) for k, v in agg(rs).items() if k in ("n","corr","direct","glance","words","pass1")})
