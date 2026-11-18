"""Generates questions.jsonl and screens/*.jpg. Run: .venv/bin/python evals/build_questions.py"""
import json, textwrap
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
FONT = "/System/Library/Fonts/Menlo.ttc"

def render(name, text, theme="dark", title="Problem"):
    f = ImageFont.truetype(FONT, 24); fb = ImageFont.truetype(FONT, 26)
    lines = []
    for ln in text.split("\n"):
        lines += textwrap.wrap(ln, 80, replace_whitespace=False, drop_whitespace=False) or [""]
    W, lh = 1400, 36
    H = 150 + lh * len(lines) + 60
    bg, fg, bar, acc = ((30, 30, 30), (212, 212, 212), (50, 50, 52), (86, 156, 214)) if theme == "dark" else \
                       ((255, 255, 255), (38, 38, 38), (240, 240, 240), (0, 120, 200))
    im = Image.new("RGB", (W, H), bg); d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 64], fill=bar)
    d.text((30, 18), title, font=fb, fill=acc)
    y = 110
    for ln in lines:
        d.text((60, y), ln, font=f, fill=fg); y += lh
    p = HERE / "screens" / f"{name}.jpg"
    im.save(p, "JPEG", quality=85)
    return str(p.relative_to(HERE))

Q = []
def add(id, category, mode, transcript, key_points, screen_text=None, typed=None, followups=None, noisy=False, theme="dark", title="Problem"):
    it = dict(id=id, category=category, mode=mode, transcript=transcript.strip(), key_points=key_points, noisy=noisy)
    if typed: it["typed"] = typed
    if screen_text:
        it["screen_text"] = screen_text; it["image"] = render(id, screen_text, theme, title)
    if followups: it["followups"] = followups
    Q.append(it)

# ---------------- ENGINEERING ----------------
T, F, H, S, D, M, C, G = ("thermo", "fluids", "heat_transfer", "statics_dynamics", "mech_materials", "materials", "controls", "design_gdt")

add("eng01", T, "ask", """
[them] Okay so for the exam I keep getting stuck on the heat engine problems.
[me] Sure, what's the setup?
[them] A reservoir at six hundred kelvin, sink at three hundred. What's the best efficiency anyone could ever get?
[me] That's the Carnot limit, right, let me make sure I give you the number.
[them] And does it matter what working fluid you use?""",
 ["eta = 1 - Tc/Th = 50%", "Independent of working fluid", "Temperatures must be absolute (K)"])

add("eng02", T, "ask", """
[them] I'm looking at the Otto cycle homework, compression ratio of nine.
[me] Ideal cycle, air standard?
[them] Yeah, gamma one point four. What's the thermal efficiency?
[me] One minus r to the minus gamma minus one, I just want to double check the number.""",
 ["eta = 1 - r^(1-gamma) = 1 - 9^-0.4", "approx 58.5% (0.585)", "Air-standard cold assumptions; depends only on r and gamma"])

add("eng03", T, "ask", """
[them] I don't get why a heat engine can't just turn all the heat into work. That would still conserve energy.
[me] Right, the first law is satisfied.
[them] So what stops it?
[me] It's the second law, but I want to explain it properly.""",
 ["Second law (Kelvin-Planck): no cycle can convert all heat from a single reservoir into work", "Must reject some heat to a cold sink; entropy of the cold side must increase to compensate", "First law only says energy is conserved, not which direction processes go"],
 followups=[dict(mode="ask", transcript_add="[them] Wait, why does entropy have to go up though? Like where does that come from?",
                 note="follow-up: why must entropy increase", key_points=["Statistical/microstate or Clausius inequality explanation: heat flows hot to cold, irreversibility generates entropy", "Delta S_total >= 0 for isolated system", "Should build on previous answer, not restart"]),
            dict(mode="deeper", transcript_add="", note="deeper hotkey", key_points=["Goes deeper: e.g. Clausius inequality or microstates or worked example with Q/T numbers", "Correct math"])])

add("eng04", T, "ask", """
[them] Quick refrigeration one. A fridge pulls three kilowatts out of the cold space.
[me] And the COP?
[them] Three. How much power is the compressor drawing, and how much heat goes out the back?""",
 ["W = Q_L/COP = 1 kW", "Heat rejected Q_H = Q_L + W = 4 kW"])

add("eng05", T, "ask", """
[them] Air at three hundred kelvin and one bar goes through a compressor to eight bar.
[me] Is it isentropic?
[them] Yeah assume isentropic, ideal gas, constant specific heats. What's the exit temperature?
[them] Their notes said T two over T one equals P two over P one to the gamma minus one over gamma, I just want the number.""",
 ["T2 = T1 (P2/P1)^((k-1)/k) with k=1.4", "T2 approx 543 K (about 270 C)", "Absolute temperatures"], noisy=True)

add("eng06", F, "ask", """
[them] So for the lab we've got water flowing through a five centimeter pipe at one meter per second.
[me] Room temperature?
[them] Yeah. Is it laminar or turbulent? My teacher keeps talking about the rentals number and I never know the threshold.
[me] Let me pull that up.""",
 ["Re = V D / nu = 1*0.05/1e-6 = 50,000 (nu approx 1e-6 m^2/s)", "Turbulent (pipe transition about 2300-4000)", "Rentals number = Reynolds number"], noisy=True)

add("eng07", F, "ask", """
[them] Here's my problem. Water in a ten centimeter pipe at two meters per second, then it narrows to five centimeters.
[me] Like a venturi?
[them] Yeah. What's the velocity in the throat and how much does the pressure drop? Assume bernoullis holds.
[me] Density one thousand.""",
 ["Continuity: V2 = V1 (D1/D2)^2 = 8 m/s", "dP = 0.5 rho (V2^2 - V1^2) = 0.5*1000*(64-4) = 30 kPa", "Steady, incompressible, inviscid, horizontal"], noisy=True)

add("eng08", F, "ask", """
[them] Laminar flow in a pipe, we use Hagen Poiseuille, right?
[me] Yes, pressure drop for fixed flow rate.
[them] If I double the diameter and keep the same flow rate and fluid, what happens to the pressure drop?
[me] I think it's a big factor but I'd like to be sure.""",
 ["Delta P proportional to Q mu L / D^4 for laminar", "Doubling D reduces pressure drop by 16x (factor 1/16)"],
 followups=[dict(mode="ask", transcript_add="[them] Okay and what if the flow is turbulent instead, does the same scaling hold?",
                 note="follow-up: turbulent scaling", key_points=["Turbulent: Darcy-Weisbach dP = f (L/D) rho V^2/2 with V ~ Q/D^2, so dP ~ f/D^5", "Roughly 1/32 for constant f, but f depends on Re and roughness so a bit less", "Not the same 1/16 law"])])

add("eng09", F, "ask", """
[them] Why do golf balls have dimples? My professor said it makes them go farther which sounds backwards, rougher means more drag.
[me] It's about the boundary layer.
[them] Can you explain that in simple terms?""",
 ["Dimples trip the boundary layer to turbulent", "Turbulent boundary layer stays attached longer, separation point moves rearward, wake narrows", "Lower pressure (form) drag outweighs added skin friction"])

add("eng10", F, "ask", """
[them] I need the speed of sound in air at three hundred kelvin for a Mach number calc.
[me] Gamma 1.4, R is two eighty seven.
[them] And if the plane is at two hundred and fifty meters per second what's the Mach?""",
 ["a = sqrt(gamma R T) approx 347 m/s", "M = 250/347 approx 0.72 (subsonic)"])

add("eng11", H, "ask", """
[them] A wall, concrete, point eight watts per meter kelvin conductivity, twenty centimeters thick.
[me] Steady one dimensional?
[them] Yeah. Ten square meters, twenty degrees difference across. How much heat flows through?""",
 ["q = k A dT / L = 0.8*10*20/0.2", "= 800 W", "Steady 1D conduction"])

add("eng12", H, "ask", """
[them] What's the bio number and why do I check it before I use lumped capacitance?
[me] That's the Biot number, right.
[them] Yeah I always mix up what it compares.""",
 ["Bi = h Lc / k_solid, ratio of internal conduction resistance to external convection resistance", "Lumped capacitance valid when Bi < 0.1 (uniform internal temperature)", "Lc = V/A"], noisy=True)

add("eng13", H, "ask", """
[them] In an interview they asked me why fins increase heat transfer and when you wouldn't use them.
[me] Okay, answer that for me.
[them] I said more surface area but I felt like there was more to it.""",
 ["Fins add surface area A in q = hA dT", "Most useful when h is low (gases/natural convection), material has high k", "Not useful when h is already high (boiling, liquids) or fin is too long/thin (tip temperature approaches ambient) or adds too much weight/cost; fin resistance can exceed benefit when hL/k large (Biot)"],
 followups=[dict(mode="typed", typed="what is fin efficiency", transcript_add="", note="typed follow-up", key_points=["eta_f = actual heat transfer / heat transfer if entire fin at base temperature", "Between 0 and 1; for a straight fin tanh(mL)/(mL), m = sqrt(hP/kA_c)"])])

add("eng14", H, "ask", """
[them] A black surface at five hundred kelvin, one square meter, in a big cold room. How much does it radiate?
[me] Stefan Boltzmann.
[them] Sigma is five point six seven times ten to the minus eight. What's the power?""",
 ["q = sigma A T^4 = 5.67e-8 * 500^4", "approx 3.5 kW (3544 W)", "Black body emissivity 1"])

add("eng15", S, "screen", """
[them] I'll share my screen. This is the beam problem from the quiz.
[me] Okay.
[them] I never remember where the max moment is.""",
 ["Reactions 5 kN each (symmetry)", "Max moment at midspan M = PL/4 = 10 kN*m", "Shear is +/-5 kN, changes sign at the load"],
 screen_text="""Problem 3.  A simply supported beam of length L = 4 m carries a single downward
point load P = 10 kN at midspan.

(a) Find the support reactions.
(b) Find the maximum bending moment and where it occurs.""", theme="light", title="Statics Quiz 2 - Problem 3")

add("eng16", D, "ask", """
[me] You were asking about the cantilever.
[them] Yeah, point load at the free end. Where's bending stress highest and where's shear stress highest?
[them] My answer was both at the wall.""",
 ["Bending moment max at fixed support; bending stress max at outermost fibers (top/bottom) there, sigma = M c / I", "Shear force constant along beam; max shear stress at neutral axis (tau = VQ/Ib, 1.5 V/A for rectangle)", "Max bending stress is at the surface, max shear at the neutral axis, so 'both at the wall' is half right (location along the beam), but across the section they are at different places"])

add("eng17", S, "ask", """
[them] Two kilogram block on a thirty degree incline, friction coefficient point two.
[me] Sliding down?
[them] Yeah starts from rest. What's the acceleration?""",
 ["a = g (sin30 - mu cos30) = 9.81*(0.5-0.2*0.866)", "approx 3.2 m/s^2 down the slope", "Mass cancels"])

add("eng18", S, "ask", """
[them] Mass on a spring, k is two hundred newtons per meter, mass is two kilograms.
[me] Natural frequency?
[them] Yeah, and the period. I always forget omega versus f.""",
 ["omega_n = sqrt(k/m) = 10 rad/s", "f = omega/2pi approx 1.59 Hz", "T approx 0.628 s"])

add("eng19", D, "ask", """
[them] Steel rod, ten millimeter diameter, ten kilonewtons in tension.
[me] Stress and strain?
[them] Modulus is two hundred gigapascals. What's the normal stress and strain, and does it yield if yield is two fifty megapascals?""",
 ["A = pi d^2/4 = 78.5 mm^2", "sigma = 10,000/78.5 approx 127 MPa", "epsilon = sigma/E approx 6.4e-4", "Does not yield (127 < 250 MPa; factor of safety about 2)"])

add("eng20", D, "ask", """
[them] Column buckling. Euler formula.
[me] Pinned pinned versus fixed free?
[them] Yeah how much weaker is a fixed free column than a pinned pinned one, same everything else?""",
 ["P_cr = pi^2 E I / (K L)^2", "K = 1 for pinned-pinned, 2 for fixed-free (cantilever)", "Critical load is 4x lower for fixed-free"])

add("eng21", M, "ask", """
[them] Why do aluminum parts in aircraft have fatigue issues even when stresses are below yield?
[me] There's a difference between steel and aluminum on that.
[them] Is that the endurance limit thing?""",
 ["Fatigue failure from cyclic loading via crack initiation/growth even below yield", "Steels (ferrous) show an endurance limit on the S-N curve; aluminum does not, so it eventually fails at any stress amplitude (fatigue strength specified at e.g. 10^7-10^8 cycles)", "Design implication: damage tolerance, stress concentrations, inspection"])

add("eng22", M, "ask", """
[them] Interviewer asked me why titanium shows up on aircraft when it's so expensive.
[me] And what did you say?
[them] Strength to weight I think but they wanted more.""",
 ["High specific strength; retains strength at elevated temperature where aluminum fails", "Excellent corrosion resistance", "Galvanically compatible with carbon fiber composites (aluminum corrodes against CFRP) and similar thermal expansion", "Drawbacks: cost, hard to machine"])

add("eng23", C, "ask", """
[them] For controls we were told PID but the three terms just feel like magic.
[me] What parts are confusing?
[them] What does each one actually do to the response?""",
 ["P: proportional to current error; faster response, but leaves steady-state error and too much causes oscillation", "I: integrates past error; eliminates steady-state error, can add overshoot and windup", "D: reacts to rate of change; adds damping, reduces overshoot, amplifies noise"],
 followups=[dict(mode="ask", transcript_add="[them] Okay and what's integrator windup? My professor mentioned it but moved on.",
                 note="follow-up: windup", key_points=["Integral keeps accumulating while actuator is saturated, so a large stored value causes big overshoot/slow recovery", "Fix: anti-windup (clamp integrator, back-calculation, conditional integration)"])])

add("eng24", C, "ask", """
[them] Second order system, damping ratio is point five.
[me] Percent overshoot?
[them] Yeah, and roughly how does that relate to the pole locations?""",
 ["%OS = exp(-pi zeta/sqrt(1-zeta^2)) approx 16.3%", "Poles at -zeta wn +/- j wn sqrt(1-zeta^2); angle from negative real axis = arccos(zeta) = 60 degrees"])

add("eng25", G, "ask", """
[them] Okay GD&T. What's the actual difference between position and just plus minus tolerancing on a hole?
[me] And MMC?
[them] Yeah what does maximum material condition do to the position tolerance? The interviewer kept asking about bonus tolerance.""",
 ["Position gives a (cylindrical) tolerance zone relative to datums, versus rectangular +/- zone, so more area and clearer inspection", "MMC: hole smallest/ pin largest (most material)", "As the feature departs from MMC toward LMC, bonus tolerance equal to the departure is added to the stated position tolerance (functional gauging)"])

add("eng26", G, "screen", """
[them] Here's the tolerance stack from my design class.
[me] Okay, worst case or statistical?
[them] Do both, they want the total.""",
 ["Worst case = sum of tolerances = +/-0.20 mm (nominal 50.00 mm)", "RSS = sqrt(0.05^2+0.10^2+0.05^2) approx +/-0.12 mm", "Worst case is conservative; RSS assumes independent, centered distributions"],
 screen_text="""Tolerance stack-up: three parts stacked end to end in a housing.

   Part A   10.00 +/- 0.05 mm
   Part B   25.00 +/- 0.10 mm
   Part C   15.00 +/- 0.05 mm

Find the nominal overall length and the total tolerance using
(a) worst-case analysis  (b) RSS (statistical) analysis.""", theme="light", title="Design for Manufacturing - HW 6")

# ---------------- CODING ----------------
A, B, TR, DP, CX, SD = "arrays_hashing", "stacks_queues", "trees_graphs", "dp", "complexity", "system_design"

add("cod01", A, "screen", """
[them] Alright, here's the problem, take a look.
[me] Okay.
[them] Talk me through your approach before you code it.""",
 ["Hash map of value->index (complement lookup) in one pass, O(n) time O(n) space", "Check complement before inserting to avoid using same element twice", "Brute force is O(n^2); sorting+two pointers loses indices"],
 screen_text="""Pair Sum

Given an array of integers `nums` and an integer `target`, return the indices
of the two numbers that add up to `target`.

You may assume exactly one solution exists, and you may not use the same
element twice. Return the answer in any order.

Example:
  nums = [2, 7, 11, 15], target = 9   ->   [0, 1]

Constraints:
  2 <= nums.length <= 10^4
  -10^9 <= nums[i] <= 10^9""", title="pair_sum.py")

add("cod02", B, "screen", """
[them] Next one. Bracket matching.
[me] Is it just parentheses?
[them] Read the prompt. What's your plan and what's the complexity?""",
 ["Stack: push openers, on closer pop and check the matching type; also fail if stack empty", "At end stack must be empty", "O(n) time, O(n) space"],
 screen_text="""Valid Brackets

Given a string `s` containing only the characters ( ) { } [ ], determine
whether the input string is valid.

A string is valid if:
  1. Open brackets are closed by the same type of bracket.
  2. Open brackets are closed in the correct order.
  3. Every close bracket has a corresponding open bracket.

Examples:
  "()[]{}"  -> true
  "(]"      -> false
  "([{}])"  -> true""", title="valid_brackets.py")

add("cod03", A, "screen", """
[them] This is the intervals problem. How would you approach it?
[me] Sort first, I think.
[them] Yeah, tell me why and what the complexity ends up being.""",
 ["Sort by start time; iterate and merge into last output interval if start <= last end, extending end with max", "O(n log n) time dominated by sort, O(n) output space", "Touching intervals (end==start) merge per the examples"],
 screen_text="""Merge Intervals

Given a list of intervals where intervals[i] = [start_i, end_i], merge all
overlapping intervals and return the non-overlapping intervals that cover
every interval in the input.

Example 1:
  [[1,3],[2,6],[8,10],[15,18]]  ->  [[1,6],[8,10],[15,18]]
Example 2:
  [[1,4],[4,5]]                 ->  [[1,5]]""", title="merge_intervals.py")

add("cod04", B, "screen", """
[them] Okay design question, but code it. Cache class on the screen.
[me] Is there a time requirement on get and put?
[them] It's in the prompt. How would you structure it?""",
 ["Hash map for key->node plus doubly linked list ordered by recency (head=MRU, tail=LRU)", "get: move node to front; put: update/insert at front, evict tail when over capacity", "Both O(1); (Python could use OrderedDict)"],
 screen_text="""LRU Cache

Design a data structure that follows the constraints of a Least Recently
Used (LRU) cache.

class LRUCache:
    def __init__(self, capacity: int): ...
    def get(self, key: int) -> int: ...      # -1 if key not present
    def put(self, key: int, value: int): ... # evict LRU key if over capacity

Both get and put must run in O(1) average time.""", title="lru_cache.py",
 followups=[dict(mode="ask", transcript_add="[them] Why a doubly linked list though? Couldn't you just use a regular list or a singly linked list?",
                 note="follow-up: why doubly linked", key_points=["Need O(1) removal of an arbitrary node (on access): with a doubly linked list you can unlink using prev/next pointers; singly linked needs the predecessor (O(n) scan)", "A plain Python list gives O(n) remove/move", "Should build on prior answer"])])

add("cod05", TR, "screen", """
[them] Grid problem. Walls and open cells, find the shortest route.
[me] Four directions?
[them] Yeah. What algorithm and why not DFS?""",
 ["BFS from start (queue) since all moves cost 1, first time reaching target is shortest", "Track visited, track distance per level, return -1 if unreachable", "O(R*C) time and space", "DFS doesn't guarantee shortest path"],
 screen_text="""Shortest Path in a Grid

You are given an m x n grid where 0 is an open cell and 1 is a wall.
Starting at the top-left cell (0, 0), return the minimum number of steps
to reach the bottom-right cell (m-1, n-1), moving up, down, left or right.
If there is no path, return -1.

Example:
  grid = [[0,0,1],
          [1,0,1],
          [1,0,0]]      ->   4""", title="grid_path.py")

add("cod06", A, "screen", """
[them] Last one for the round. Frequent elements.
[me] Can I assume k is valid?
[them] Sure. What's the best complexity you can get and how?""",
 ["Count with hash map (O(n))", "Then either min-heap of size k: O(n log k), or bucket sort by frequency: O(n)", "Sorting all counts is O(n log n); O(n) bucket approach beats the required better-than-n-log-n"],
 screen_text="""Top K Frequent Elements

Given an integer array `nums` and an integer `k`, return the `k` most
frequent elements. You may return the answer in any order.

Example:
  nums = [1,1,1,2,2,3], k = 2   ->   [1, 2]

Follow-up: your algorithm's time complexity must be better than O(n log n),
where n is the array's size.""", title="top_k_frequent.py")

add("cod07", CX, "ask", """
[them] So sorting the array first, what's that cost?
[me] Big o of n log in.
[them] And then a binary search after is?
[me] Log in, so overall dominated by the sort, right?""",
 ["Sorting O(n log n); binary search O(log n)", "Overall O(n log n) if searching once; if searching many times amortizes", "Interprets 'n log in' as n log n"], noisy=True)

add("cod08", TR, "ask", """
[them] When would you pick BFS versus DFS for a tree or graph?
[me] It depends on the problem.
[them] Give me concrete cases for each, and what the memory tradeoff is.""",
 ["BFS: shortest path in unweighted graph, level-order; queue; memory O(width)", "DFS: exhaustive search, topological sort, cycle detection, backtracking, path existence; stack/recursion; memory O(depth)", "Both O(V+E)"])

add("cod09", DP, "ask", """
[them] Okay classic one. You can climb one or two steps at a time, how many ways to reach step n?
[me] That's fibonacci.
[them] Walk me through how you'd solve it and what the complexity is.""",
 ["ways(n) = ways(n-1) + ways(n-2), base ways(1)=1, ways(2)=2", "Naive recursion is exponential O(2^n); memoization or bottom-up DP is O(n)", "Can keep two variables for O(1) space"],
 followups=[dict(mode="ask", transcript_add="[them] Nice. Can you do it in constant space?", note="follow-up: O(1) space", key_points=["Keep only the previous two values and iterate (a, b = b, a+b), O(n) time O(1) space", "Mention closed-form/matrix exponentiation O(log n) optional", "Builds on previous answer"])])

add("cod10", TR, "ask", """
[them] Given the root of a binary search tree, how do I check it's actually valid?
[me] You check left is smaller and right is bigger.
[them] Is that enough? Be careful here.""",
 ["Checking only immediate children is NOT enough", "Pass down min/max bounds (or in-order traversal strictly increasing)", "O(n) time, O(h) space"])

add("cod11", A, "typed", """
[them] We're on a linked list question now.
[me] Okay.""",
 ["Floyd's tortoise and hare: slow moves 1, fast moves 2; if they meet there is a cycle", "O(n) time O(1) space; vs hash set O(n) space", "Cycle start: reset one pointer to head and move both 1 step at a time (optional)"],
 typed="how do you detect a cycle in a linked list in O(1) space")

add("cod12", SD, "ask", """
[them] System design lite. Design a URL shortener.
[me] Scale?
[them] A hundred million new URLs a month, reads way higher than writes. Give me the high level.""",
 ["API: create short URL, redirect (HTTP 301/302); read-heavy", "Generate unique short code (base62 of counter/ID or hash with collision handling), KV store/DB mapping code->URL", "Cache hot keys (CDN/Redis), horizontal scaling/sharding by key; ~40 writes/s and much higher reads", "Mention expiry/analytics/custom alias tradeoffs; 7 chars base62 about 3.5 trillion"])

add("cod13", CX, "ask", """
[them] What's the time complexity of naive recursive fibonacci?
[me] Exponential I believe.
[them] Exact, and how does memoization change it?""",
 ["Naive recursion: O(2^n) (tight bound about 1.618^n)", "Memoized: O(n) time, O(n) space, each subproblem computed once"])

add("cod14", A, "ask", """
[them] Two pointers. Container with most water.
[me] The array of heights?
[them] Yeah, why is it okay to move the shorter pointer and not the taller one?""",
 ["Area = min(h[l],h[r]) * (r-l); start at both ends", "Moving the taller pointer inward can't help: width shrinks and height still limited by the shorter line, so area can't increase", "Moving the shorter may find a taller line; O(n) time O(1) space"])

add("cod15", B, "ask", """
[them] Daily temperatures. For each day, how many days until a warmer one.
[me] Brute force is n squared.
[them] What's the faster approach and why does it work?""",
 ["Monotonic decreasing stack of indices", "On a warmer temp, pop smaller indices and set answer = i - popped index", "Each element pushed/popped once: O(n) time, O(n) space"])


NOISE = {
 "eng01": [("Carnot limit", "car not limit"), ("reservoir", "reservation")],
 "eng02": [("Otto cycle", "auto cycle"), ("gamma", "gamma")],
 "eng09": [("boundary layer", "boundary lair")],
 "eng10": [("Mach number", "mock number")],
 "eng14": [("Stefan Boltzmann", "Stefan Bolt Min")],
 "eng16": [("cantilever", "can't lever")],
 "eng20": [("Euler", "oiler")],
 "eng24": [("damping ratio", "dam ping ratio")],
 "cod09": [("fibonacci", "fibber natchi")],
 "cod10": [("binary search tree", "binary search three")],
}
def apply_noise():
    for q in Q:
        for old, new in NOISE.get(q["id"], []):
            if old in q["transcript"]:
                q["transcript"] = q["transcript"].replace(old, new); q["noisy"] = True
            else:
                print("noise miss", q["id"], old)

if __name__ == "__main__":
    apply_noise()
    with open(HERE / "questions.jsonl", "w") as f:
        for q in Q: f.write(json.dumps(q) + "\n")
    cats = {}
    for q in Q: cats[q["category"]] = cats.get(q["category"], 0) + 1
    print(len(Q), sum(q["noisy"] for q in Q), "noisy", sum(1 for q in Q if q.get("followups")), "chains", cats)
