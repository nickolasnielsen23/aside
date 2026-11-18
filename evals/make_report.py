import json, subprocess, sys
from pathlib import Path
from summarize import load, agg, by_cat
H = Path(__file__).parent; R = H / "results"
NAMES = [n for n in ("v1", "v2", "v3", "v4") if (R / f"{n}.judged.jsonl").exists() and (R / f"{n}_coding.judged.jsonl").exists()]
f1 = lambda x: "-" if x != x else f"{x:.1f}"
f2 = lambda x: "-" if x != x else f"{x:.2f}"
def table(rows, code=False):
    hdr = "| category | n | correctness (0-2) | direct % | glanceable % | p50 TTFT s | p90 TTFT s | avg words | avg $/answer | spend $ |" + (" pass@1 % |" if code else "")
    out = [hdr, "|" + "---|" * (hdr.count("|") - 1)]
    for c, rs in list(by_cat(rows).items()) + [("**ALL**", rows)]:
        a = agg(rs)
        out.append(f"| {c} | {a['n']} | {f2(a['corr'])} | {f1(a['direct'])} | {f1(a['glance'])} | {f2(a['p50'])} | {f2(a['p90'])} | {f1(a['words'])} | {a['cost']:.4f} | {a['spend']:.3f} |" + (f" {f1(a.get('pass1', float('nan')))} ({a.get('nex','')}) |" if code else ""))
    return "\n".join(out)
def fails(rows):
    out = []
    for r in rows:
        j = r["judge"]
        if j and (j["correctness"] < 2 or j["wrong"]):
            first = next((l for l in r["answer"].splitlines() if l.strip()), "")[:140].replace("|", "/")
            e = r.get("exec"); ex = f" exec {e['passed']}/{e['total']}." if e else ""
            out.append(f"- `{r['key']}` ({r['category']}) correctness {j['correctness']}{', FLAGGED WRONG' if j['wrong'] else ''}.{ex} Judge: {j['note']} Excerpt: \"{first}\"")
        elif r.get("exec") and r["exec"]["passed"] < r["exec"]["total"]:
            out.append(f"- `{r['key']}` ({r['category']}) judge ok but exec {r['exec']['passed']}/{r['exec']['total']}: {r['exec']['errors'][:1]}")
    return "\n".join(out) or "- none"
spend = 0.039  # initial smoke run (deleted)
for n in NAMES + ["v2b", "v4b"]:
    for suf in ("", "_coding"):
        if not (R / f"{n}{suf}.judged.jsonl").exists(): continue
        for r in load(n + suf): spend += (r["cost_usd"] or 0) + r["judge_cost"]
obs = (H / "_obs.md").read_text() if (H / "_obs.md").exists() else ""
L = ["# Aside eval report", "",
 f"Model under test: claude-sonnet-5-5 (effort low, adaptive thinking, per config.toml); judge: claude-opus-5-5. Total API spend for everything (runs + judging): **${spend:.2f}**.", "",
 "Sets: `questions.jsonl` (26 engineering + 15 coding items, 48 graded turns incl. 6 follow-up chains) and `questions_coding.jsonl` (16 coding-interview items, 20 graded turns, 8 execution-graded on hidden tests, 2 Java/C++ via context). Prompt text of every run: `prompt_candidates/vN.md`. Raw: `results/*.jsonl`, graded: `results/*.judged.jsonl`.", "",
 "## v1 (current prompts/system.md) - set 1: engineering + basic coding", table(load("v1")), "",
 "## v1 - set 2: coding-interview round (AI-allowed)", table(load("v1_coding"), True), ""]
a = agg(load("v1_coding"))
L += [f"Code rubric (set 2, v1): approach-line {f1(a.get('approach_line',float('nan')))}%, complexity stated {f1(a.get('complexity',float('nan')))}%, code complete/idiomatic {f1(a.get('code_complete',float('nan')))}%, edge cases {f1(a.get('edge_cases',float('nan')))}%.", "",
 "## v1 items with correctness < 2, flagged wrong, or failing hidden tests", "### Set 1", fails(load("v1")), "", "### Set 2", fails(load("v1_coding")), "", obs, "",
 "## Prompt candidate comparison", "",
 "| prompt | set | corr | direct % | glanceable % | fmt % | follow-up % | avg words | p50 TTFT | p90 TTFT | $/answer | #wrong | #corr<2 | pass@1 % | approach % | complexity % | code ok % | edge % |", "|" + "---|" * 18]
for n in NAMES:
    for suf, nm in (("", "eng+basic"), ("_coding", "coding")):
        a = agg(load(n + suf))
        L.append(f"| {n} | {nm} | {f2(a['corr'])} | {f1(a['direct'])} | {f1(a['glance'])} | {f1(a['fmt'])} | {f1(a['fu'])} | {f1(a['words'])} | {f2(a['p50'])} | {f2(a['p90'])} | {a['cost']:.4f} | {a['wrong']} | {a['lt2']} | {f1(a.get('pass1', float('nan')))} | {f1(a.get('approach_line', float('nan')))} | {f1(a.get('complexity', float('nan')))} | {f1(a.get('code_complete', float('nan')))} | {f1(a.get('edge_cases', float('nan')))} |")
L += ["", "Engineering-only slice (set 1, categories other than the coding ones):", "", "| prompt | corr | glanceable % | avg words |", "|---|---|---|---|"]
CODEC = {"arrays_hashing", "stacks_queues", "trees_graphs", "complexity", "dp", "system_design"}
for n in NAMES:
    a = agg([r for r in load(n) if r["category"] not in CODEC]); L.append(f"| {n} | {f2(a['corr'])} | {f1(a['glance'])} | {f1(a['words'])} |")
L += ["", "### Diffs vs v1"]
for n in NAMES[1:]:
    d = subprocess.run(["diff", "-u", str(H / "prompt_candidates/v1.md"), str(H / f"prompt_candidates/{n}.md")], capture_output=True, text=True).stdout
    L += [f"**{n}**", "```diff", d.strip(), "```", ""]
rec = (H / "_rec.md").read_text() if (H / "_rec.md").exists() else ""
L += [rec]
(H / "report.md").write_text("\n".join(L))
print("report written; spend", round(spend, 3))
