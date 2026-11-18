"""Execution-based grading: extract first ```python block, run against hidden tests in a subprocess."""
import json, re, subprocess, sys, tempfile, os
from pathlib import Path

HARNESS = r'''
import json, sys, copy
src = open(sys.argv[1]).read(); tests = json.load(open(sys.argv[2]))
res = {"passed": 0, "total": 0, "errors": []}
def norm(v, cmp):
    if cmp == "sorted": return sorted(v)
    if cmp == "set_of_sorted": return sorted(sorted(x) for x in v)
    if cmp == "float": return round(v, 6)
    return v
try:
    g = {"__name__": "solution"}
    exec(compile(src, "solution.py", "exec"), g)
except BaseException as e:
    res["errors"].append("load: %r" % (e,)); res["total"] = len(tests.get("cases", [])) or 1
    print(json.dumps(res)); sys.exit(0)
kind = tests["kind"]
if kind == "func":
    f = g.get(tests["func"])
    for c in tests["cases"]:
        res["total"] += 1
        try:
            out = f(*copy.deepcopy(c["args"]))
            if tests.get("returns_arg") is not None: out = c["args"][tests["returns_arg"]] if out is None else out
            ok = norm(out, c.get("cmp")) == norm(c["expected"], c.get("cmp"))
            if tests.get("inplace"): ok = norm(copy.deepcopy(c["args"])[0], None) is not None and ok
            if ok: res["passed"] += 1
            else: res["errors"].append("%r -> %r (want %r)" % (c["args"], out, c["expected"]))
        except BaseException as e:
            res["errors"].append("%r raised %r" % (c["args"], e))
elif kind == "class":
    # ops: list of [method, args, expected]; case = {"init": [...], "ops": [...]}
    cls = g.get(tests["cls"])
    for c in tests["cases"]:
        res["total"] += 1
        try:
            o = cls(*c["init"]); bad = None
            for m, a, e in c["ops"]:
                r = getattr(o, m)(*a)
                if e is not None and r != e: bad = "%s%r -> %r (want %r)" % (m, a, r, e); break
            if bad is None: res["passed"] += 1
            else: res["errors"].append(bad)
        except BaseException as e:
            res["errors"].append("raised %r" % (e,))
print(json.dumps(res))
'''

def extract_python(text: str):
    m = re.search(r"```(?:python|py)\s*\n(.*?)```", text, re.S | re.I)
    return m.group(1) if m else None

def run_tests(answer: str, tests: dict, timeout=5):
    code = extract_python(answer)
    if code is None:
        return {"passed": 0, "total": len(tests["cases"]), "errors": ["no python block"], "has_code": False}
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "sol.py").write_text(code); (d / "t.json").write_text(json.dumps(tests)); (d / "h.py").write_text(HARNESS)
        try:
            p = subprocess.run([sys.executable, "-I", str(d / "h.py"), str(d / "sol.py"), str(d / "t.json")],
                               capture_output=True, text=True, timeout=timeout, cwd=str(d),
                               env={"PATH": os.environ.get("PATH", "")})
            out = json.loads(p.stdout.strip().splitlines()[-1])
        except subprocess.TimeoutExpired:
            return {"passed": 0, "total": len(tests["cases"]), "errors": ["timeout"], "has_code": True}
        except Exception as e:
            return {"passed": 0, "total": len(tests["cases"]), "errors": ["harness: %r" % (e,)], "has_code": True}
    out["has_code"] = True; out["errors"] = out["errors"][:3]
    return out
