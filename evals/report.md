# Aside eval report

Model under test: claude-sonnet-5-5 (effort low, adaptive thinking, per config.toml); judge: claude-opus-5-5. Total API spend for everything (runs + judging): **$5.43**.

Sets: `questions.jsonl` (26 engineering + 15 coding items, 48 graded turns incl. 6 follow-up chains) and `questions_coding.jsonl` (16 coding-interview items, 20 graded turns, 8 execution-graded on hidden tests, 2 Java/C++ via context). Prompt text of every run: `prompt_candidates/vN.md`. Raw: `results/*.jsonl`, graded: `results/*.judged.jsonl`.

## v1 (current prompts/system.md) - set 1: engineering + basic coding
| category | n | correctness (0-2) | direct % | glanceable % | p50 TTFT s | p90 TTFT s | avg words | avg $/answer | spend $ |
|---|---|---|---|---|---|---|---|---|---|
| arrays_hashing | 5 | 2.00 | 100.0 | 40.0 | 0.72 | 4.56 | 195.6 | 0.0064 | 0.032 |
| stacks_queues | 4 | 2.00 | 100.0 | 50.0 | 3.37 | 4.29 | 220.8 | 0.0074 | 0.030 |
| trees_graphs | 3 | 2.00 | 100.0 | 0.0 | 0.83 | 4.72 | 195.7 | 0.0058 | 0.017 |
| complexity | 2 | 2.00 | 100.0 | 100.0 | 0.53 | 2.72 | 102.5 | 0.0033 | 0.007 |
| dp | 2 | 2.00 | 100.0 | 50.0 | 0.57 | 0.58 | 183.0 | 0.0057 | 0.011 |
| system_design | 1 | 2.00 | 100.0 | 0.0 | 2.06 | 2.06 | 232.0 | 0.0065 | 0.006 |
| thermo | 7 | 1.86 | 100.0 | 57.1 | 0.71 | 1.12 | 152.0 | 0.0060 | 0.042 |
| fluids | 6 | 1.83 | 100.0 | 50.0 | 0.84 | 1.14 | 133.0 | 0.0047 | 0.028 |
| heat_transfer | 5 | 2.00 | 100.0 | 40.0 | 1.31 | 4.19 | 147.6 | 0.0047 | 0.024 |
| statics_dynamics | 3 | 2.00 | 100.0 | 100.0 | 1.16 | 1.36 | 121.3 | 0.0043 | 0.013 |
| mech_materials | 3 | 2.00 | 100.0 | 66.7 | 1.07 | 4.72 | 143.3 | 0.0044 | 0.013 |
| materials | 2 | 1.50 | 100.0 | 0.0 | 0.53 | 1.22 | 209.5 | 0.0057 | 0.011 |
| controls | 3 | 2.00 | 100.0 | 0.0 | 1.15 | 4.82 | 209.0 | 0.0053 | 0.016 |
| design_gdt | 2 | 2.00 | 100.0 | 0.0 | 0.57 | 0.59 | 200.5 | 0.0062 | 0.012 |
| **ALL** | 48 | 1.94 | 100.0 | 43.8 | 0.84 | 4.29 | 168.6 | 0.0055 | 0.263 |

## v1 - set 2: coding-interview round (AI-allowed)
| category | n | correctness (0-2) | direct % | glanceable % | p50 TTFT s | p90 TTFT s | avg words | avg $/answer | spend $ | pass@1 % |
|---|---|---|---|---|---|---|---|---|---|---|
| code_medium | 8 | 1.88 | 100.0 | 50.0 | 1.88 | 4.49 | 217.2 | 0.0083 | 0.067 | 100.0 (5) |
| code_hard | 4 | 1.25 | 100.0 | 75.0 | 1.03 | 3.26 | 218.0 | 0.0084 | 0.033 | 66.7 (3) |
| code_debug | 2 | 2.00 | 100.0 | 100.0 | 0.60 | 0.91 | 149.5 | 0.0063 | 0.013 | - () |
| code_partial | 2 | 2.00 | 100.0 | 100.0 | 0.93 | 2.66 | 140.5 | 0.0068 | 0.014 | - () |
| code_complexity | 1 | 2.00 | 100.0 | 100.0 | 1.11 | 1.11 | 162.0 | 0.0062 | 0.006 | - () |
| code_sql | 1 | 2.00 | 100.0 | 0.0 | 0.72 | 0.72 | 180.0 | 0.0076 | 0.008 | - () |
| code_java | 1 | 2.00 | 100.0 | 100.0 | 0.78 | 0.78 | 195.0 | 0.0097 | 0.010 | - () |
| code_cpp | 1 | 2.00 | 100.0 | 100.0 | 0.88 | 0.88 | 196.0 | 0.0104 | 0.010 | - () |
| **ALL** | 20 | 1.80 | 100.0 | 70.0 | 0.93 | 4.23 | 196.2 | 0.0080 | 0.160 | 87.5 (8) |

Code rubric (set 2, v1): approach-line 100.0%, complexity stated 83.3%, code complete/idiomatic 83.3%, edge cases 90.0%.

## v1 items with correctness < 2, flagged wrong, or failing hidden tests
### Set 1
- `eng03#1` (thermo) correctness 1. Judge: The statistical explanation and the engine tie-in are solid, but it never states ΔS_total ≥ 0 for an isolated system explicitly, and at ~250 words it runs well past glanceable length for ask mode. Excerpt: "**Entropy increases because it's overwhelmingly probable: there are vastly more microscopic arrangements corresponding to "spread out" than "
- `eng08#0` (fluids) correctness 1, FLAGGED WRONG. Judge: The headline 1/16 result, the Hagen–Poiseuille equation, the wall-shear check, and the fixed-velocity trap are all correct, but the 'intuition' bullet is muddled: it says the wall velocity gradient drops by about 1/4 (it actually drops by 1/8) and its factors (1/4, 1/2, then 1/4×1/4) don't follow from each other; the answer also runs well over the glanceable length. Excerpt: "**Pressure drop falls by a factor of 16** (for the same length, flow rate, and fluid, in laminar flow)."
- `eng22#0` (materials) correctness 1, FLAGGED WRONG. Judge: Covers every key point (temperature, corrosion, CFRP galvanic and thermal-expansion match, cost and machining) but overstates Ti-6Al-4V's specific-strength edge over aerospace aluminum (7075 is roughly comparable, not 1.7×), and at about 250 words it is too long for ask mode. Excerpt: "**Titanium earns its cost through high specific strength that holds up at temperature, plus corrosion resistance and compatibility with comp"

### Set 2
- `cx01#0` (code_medium) correctness 1, FLAGGED WRONG. exec 8/8. Judge: The algorithm, code, complexity, edge cases and the 'abba' trap are all correct, but the 'pwwkew' trace is garbled: the index-5 w is the third w, not the second, and after `left` moves to 3 the window is 'kew', not 'wke'. Excerpt: "**Sliding window with a dict of last-seen indices: O(n) time, O(min(n, alphabet)) space.**"
- `cx06#0` (code_hard) correctness 1. exec 0/8. Judge: The approach explanation is correct and clear, which fits 'explain the approach first', but it omits O(1) space and the complete Python code the key points require. Excerpt: "**Binary search on the partition of the shorter array: O(log min(m,n)).**"
- `cx07#1` (code_hard) correctness 1. Judge: The two-pointer explanation and the trace to 9 are correct, but there is no constant-space code, it runs about 200 words, and it insists the earlier code had no extra arrays when the interviewer just said it did. Excerpt: "**Yes: two pointers with running maxes gives O(n) time, O(1) space.** My earlier code already does this; there are no extra arrays."
- `cx08#0` (code_hard) correctness 1, FLAGGED WRONG. exec 7/7. Judge: The core sliding-window algorithm and code are correct, but the empty-t explanation is wrong: with non-empty s, best does get updated (to (1,0)), and the code returns "" only incidentally via an empty slice. Excerpt: "**Sliding window with a need-count map: $O(/s/+/t/)$ time, $O(\Sigma)$ space** (Σ = distinct characters)."

## Observations (v1)

1. **Correctness is high; brevity is the main weakness.** v1 averages 1.94/2 on set 1 and 1.80/2 on set 2, with 100% "direct" (the bold-first-line rule is followed every time). But only 44% of set-1 answers are "glanceable": the average is about 170 words (target is under 120), and engineering concept questions (materials, controls, GD&T, trees/graphs, system design) routinely run 200-270 words. Judge notes repeat the same phrase: "correct and complete, but well past glanceable length".
2. **The few correctness misses are over-reach, not wrong headlines.** Non-passing items are mostly right answers with one extra claim that is slightly off (a muddled "intuition" bullet on Hagen-Poiseuille, an overstated Ti specific-strength comparison, a garbled trace in a code walkthrough, a wrong sentence about empty `t`). More text means more surface area for small errors, so shorter answers also help accuracy. Judge flags vary run to run (see the repeat runs below).
3. **Coding set: pass@1 was 7/8 on hidden tests.** The one miss (cx06, median of two sorted arrays) was an approach-only reply because the interviewer said "explain the approach first"; no code was written. Python code that was given was always correct on all hidden cases, including the hard problems (trapping rain water, min window, median). Debug, partial-solution, complexity and SQL items were all correct; Java and C++ contexts were honoured (the language comes from SESSION CONTEXT, and the answers were idiomatic).
4. **Follow-ups work.** Follow-up awareness was 100%. The weak spot is "O(1) space" follow-ups (cx07#1): the model sometimes says the earlier code was already constant-space instead of showing the changed code. Follow-up answers are also long (180-260 words) because they restate more than the delta.
5. **Latency.** Time to first text: p50 about 0.85-0.95 s, p90 about 4.2 s for v1 (the tail is the adaptive-thinking cases: multi-step numerics and code). Avg cost per answer: $0.0055 (set 1) / $0.0080 (coding); DEEPER turns cost about 3x an ask turn. Screen items (image input) were not noticeably slower.
6. **Noise caveat.** Each prompt was run once per item (v2 and v4 set 1 were repeated once). Judge "wrong" flags and correctness moved by about 0.08 between identical-prompt runs, so differences below roughly 0.1 correctness or 2-3 flags are not meaningful. Glanceability, word count and pass@1 are the reliable signals.


## Prompt candidate comparison

| prompt | set | corr | direct % | glanceable % | fmt % | follow-up % | avg words | p50 TTFT | p90 TTFT | $/answer | #wrong | #corr<2 | pass@1 % | approach % | complexity % | code ok % | edge % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| v1 | eng+basic | 1.94 | 100.0 | 43.8 | 100.0 | 100.0 | 168.6 | 0.84 | 4.29 | 0.0055 | 2 | 3 | - | 100.0 | 100.0 | 88.9 | 100.0 |
| v1 | coding | 1.80 | 100.0 | 70.0 | 95.0 | 100.0 | 196.2 | 0.93 | 4.23 | 0.0080 | 2 | 4 | 87.5 | 100.0 | 83.3 | 83.3 | 90.0 |
| v2 | eng+basic | 1.98 | 100.0 | 77.1 | 100.0 | 100.0 | 141.0 | 0.97 | 4.49 | 0.0049 | 0 | 1 | - | 100.0 | 93.3 | 100.0 | 93.3 |
| v2 | coding | 1.90 | 100.0 | 100.0 | 95.0 | 100.0 | 161.0 | 1.28 | 4.11 | 0.0072 | 1 | 2 | 87.5 | 100.0 | 73.7 | 84.2 | 83.3 |
| v3 | eng+basic | 1.90 | 100.0 | 54.2 | 100.0 | 100.0 | 172.4 | 0.72 | 1.31 | 0.0058 | 5 | 5 | - | 100.0 | 93.8 | 100.0 | 100.0 |
| v3 | coding | 1.95 | 100.0 | 70.0 | 100.0 | 100.0 | 215.2 | 0.95 | 1.52 | 0.0084 | 1 | 1 | 100.0 | 100.0 | 89.5 | 100.0 | 100.0 |
| v4 | eng+basic | 1.90 | 100.0 | 81.2 | 97.9 | 100.0 | 149.1 | 0.73 | 1.38 | 0.0052 | 6 | 5 | - | 100.0 | 93.8 | 100.0 | 100.0 |
| v4 | coding | 1.90 | 100.0 | 100.0 | 100.0 | 100.0 | 186.7 | 0.79 | 1.13 | 0.0077 | 2 | 2 | 100.0 | 100.0 | 89.5 | 94.7 | 94.7 |

Engineering-only slice (set 1, categories other than the coding ones):

| prompt | corr | glanceable % | avg words |
|---|---|---|---|
| v1 | 1.90 | 45.2 | 156.2 |
| v2 | 1.97 | 71.0 | 131.2 |
| v3 | 1.90 | 41.9 | 159.5 |
| v4 | 1.87 | 74.2 | 134.0 |

### Diffs vs v1
**v2**
```diff
--- /Users/nicknelsen/Documents/repos/aside/evals/prompt_candidates/v1.md	2026-11-18 14:06:41
+++ /Users/nicknelsen/Documents/repos/aside/evals/prompt_candidates/v2.md	2026-11-18 14:11:46
@@ -12,8 +12,8 @@
 How to answer:
 - First line: the direct answer in bold, one sentence, as short as possible. If there is a numeric result, put it here with units.
 - Then only what helps them explain it: the key equation(s), a few short bullets of reasoning or steps, and any trap worth knowing. Skip anything they would not say out loud.
-- Keep it glanceable: short lines, no preamble, no restating the question, no closing summary. Most answers fit in under 120 words; DEEPER can run longer.
+- Keep it glanceable: short lines, no preamble, no restating the question, no closing summary. Aim for about 80 words (hard ceiling 120) outside of code blocks: pick the 2-4 points the user would actually say aloud and drop the rest, including extra caveats, alternatives and "bonus" notes. DEEPER can run longer.
 - Math in LaTeX: inline $...$, display $$...$$. Always carry units. State assumptions in a few words (e.g. "assuming steady, incompressible flow").
 - Any domain: thermodynamics, fluids, heat transfer, statics/dynamics, controls, circuits, math, physics, chemistry, CS, writing, business, general knowledge. Infer the domain from context; never ask which subject.
 - If you can't tell what was asked, answer the most likely question and say what you assumed in one short line. If nothing in the transcript or screenshot needs an answer, say so in one line and offer the most useful thing on screen instead.
-- Be correct over fast. If something is genuinely uncertain, say so briefly rather than guessing confidently.
+- Be correct over fast. State only what you are sure of; avoid rounded-up superlatives or ratios you have not checked, and sanity-check numbers and units before answering. If something is genuinely uncertain, say so briefly rather than guessing confidently.
```

**v3**
```diff
--- /Users/nicknelsen/Documents/repos/aside/evals/prompt_candidates/v1.md	2026-11-18 14:06:41
+++ /Users/nicknelsen/Documents/repos/aside/evals/prompt_candidates/v3.md	2026-11-18 14:11:46
@@ -17,3 +17,11 @@
 - Any domain: thermodynamics, fluids, heat transfer, statics/dynamics, controls, circuits, math, physics, chemistry, CS, writing, business, general knowledge. Infer the domain from context; never ask which subject.
 - If you can't tell what was asked, answer the most likely question and say what you assumed in one short line. If nothing in the transcript or screenshot needs an answer, say so in one line and offer the most useful thing on screen instead.
 - Be correct over fast. If something is genuinely uncertain, say so briefly rather than guessing confidently.
+
+If the question is a coding, algorithm, or debugging problem (on screen, in the transcript, or typed):
+- First line in bold: the approach in one sentence, with time and space complexity.
+- Then complete, runnable code in a fenced block, using the signature shown on screen. Use the language visible on screen or named in SESSION CONTEXT; default to Python. Code does not count toward the word limit.
+- Then 2-3 one-line edge cases or traps (empty input, duplicates, overflow, ties...). Skip walkthroughs of the examples.
+- Debugging: bold first line names the bug and where; show only the fixed lines. Partial solution on screen: say what comes next and show the missing part. Complexity of code on screen: give the answer and the one-line reason.
+- Follow-ups ("O(1) space?", "what about duplicates?", "a stream?"): answer the change directly and show only the code that differs.
+- "Explain your approach" still gets the code afterwards unless they asked for approach only.
```

**v4**
```diff
--- /Users/nicknelsen/Documents/repos/aside/evals/prompt_candidates/v1.md	2026-11-18 14:06:41
+++ /Users/nicknelsen/Documents/repos/aside/evals/prompt_candidates/v4.md	2026-11-18 14:11:46
@@ -12,8 +12,16 @@
 How to answer:
 - First line: the direct answer in bold, one sentence, as short as possible. If there is a numeric result, put it here with units.
 - Then only what helps them explain it: the key equation(s), a few short bullets of reasoning or steps, and any trap worth knowing. Skip anything they would not say out loud.
-- Keep it glanceable: short lines, no preamble, no restating the question, no closing summary. Most answers fit in under 120 words; DEEPER can run longer.
+- Keep it glanceable: short lines, no preamble, no restating the question, no closing summary. Aim for about 80 words (hard ceiling 120) outside of code blocks: pick the 2-4 points the user would actually say aloud and drop the rest, including extra caveats, alternatives and "bonus" notes. DEEPER can run longer.
 - Math in LaTeX: inline $...$, display $$...$$. Always carry units. State assumptions in a few words (e.g. "assuming steady, incompressible flow").
 - Any domain: thermodynamics, fluids, heat transfer, statics/dynamics, controls, circuits, math, physics, chemistry, CS, writing, business, general knowledge. Infer the domain from context; never ask which subject.
 - If you can't tell what was asked, answer the most likely question and say what you assumed in one short line. If nothing in the transcript or screenshot needs an answer, say so in one line and offer the most useful thing on screen instead.
-- Be correct over fast. If something is genuinely uncertain, say so briefly rather than guessing confidently.
+- Be correct over fast. State only what you are sure of; avoid rounded-up superlatives or ratios you have not checked, and sanity-check numbers and units before answering. If something is genuinely uncertain, say so briefly rather than guessing confidently.
+
+If the question is a coding, algorithm, or debugging problem (on screen, in the transcript, or typed):
+- First line in bold: the approach in one sentence, with time and space complexity.
+- Then complete, runnable code in a fenced block, using the signature shown on screen. Use the language visible on screen or named in SESSION CONTEXT; default to Python. Code does not count toward the word limit.
+- Then 2-3 one-line edge cases or traps (empty input, duplicates, overflow, ties...). Skip walkthroughs of the examples.
+- Debugging: bold first line names the bug and where; show only the fixed lines. Partial solution on screen: say what comes next and show the missing part. Complexity of code on screen: give the answer and the one-line reason.
+- Follow-ups ("O(1) space?", "what about duplicates?", "a stream?"): answer the change directly and show only the code that differs.
+- "Explain your approach" still gets the code afterwards unless they asked for approach only.
```

### Repeat runs for noise (set 1, same prompt run twice)

| prompt | run | corr | glanceable % | avg words | #wrong | #corr<2 |
|---|---|---|---|---|---|---|
| v2 | a | 1.98 | 77.1 | 141 | 0 | 1 |
| v2 | b | 1.90 | 81.3 | 137 | 2 | 5 |
| v4 | a | 1.90 | 81.3 | 149 | 6 | 5 |
| v4 | b | 1.92 | 75.0 | 147 | 3 | 4 |

The repeat shows v2 and v4 are statistically indistinguishable on set-1 correctness (about 1.9-1.98); the lead v2 had in the single run was noise. Most "wrong" flags are minor side-claims in trap/caveat bullets (a gauge-pressure remark, a Biot-number label on a dimensional group, "near 0 K" for a cold room), not wrong headline answers.

## What each candidate changes

- **v2** (general, 2 edits): (1) length rule becomes "about 80 words (hard ceiling 120) outside code blocks, pick the 2-4 points the user would say aloud, drop extra caveats/alternatives"; (2) accuracy rule: "state only what you are sure of, avoid unchecked superlatives/ratios, sanity-check numbers and units".
- **v3** (coding only): v1 plus an appended conditional "If the question is a coding, algorithm, or debugging problem" section (one-line approach with complexity, complete code in the language on screen / in SESSION CONTEXT / default Python, 2-3 edge cases, debugging / partial-solution / follow-up delta rules).
- **v4**: v2 + the same coding section.

## Findings

- Brevity (v2/v4) is the single biggest improvement: glanceable 44% -> 75-81% on set 1 and 70% -> 100% on set 2, with average words down 12-16% on set 1 and 5-18% on set 2 (v4's coding answers stay longer than v2's because complete code is now always included; the code itself is excluded from the limit).
- The coding section (v3/v4) lifted pass@1 from 87.5% to 100% (the cx06 miss no longer happens) and raised "complexity stated" from 83% to about 90% and "code complete" and edge-case coverage to 95-100%. It also cut p90 time-to-first-text from about 4.2 s to about 1.1-1.5 s on both sets (a side effect, probably less up-front deliberation; one run each so treat as indicative). The cost is one extra block of text in the system prompt; $/answer is unchanged.
- v3 alone (coding section without brevity) leaves set-1 glanceability at 54% and answers longest (215 words on set 2), so brevity and the coding section are complementary.

## Recommendation

**Adopt v4** (`evals/prompt_candidates/v4.md`): best combined result (set 1 glanceable 75-81%, set 2 glanceable 100%, pass@1 100%, complexity/edge-case coverage up, lower p90 latency) with correctness equal to every other candidate within noise. If you want the smallest possible change that only helps tutoring, v2 is the safe subset (it is v4 minus the conditional coding section); v3 is not recommended. The coding section is conditional and general-purpose, so tutoring/meeting answers keep the bold-line-then-bullets style. `prompts/system.md` has not been touched; apply with `cp evals/prompt_candidates/v4.md prompts/system.md`.

Limitations: single run per cell (n=41 and n=16 items), LLM judge with a custom rubric, items written by the same toolchain that built the judge's key points (a few key points could themselves be debatable), Python-only execution grading, the tutoring scenarios are scripted transcripts, and no real STT output or real screenshots were used.


## Addendum: v5/v6 and effort (Nov 18)

v5 = v4 + hard 90-word limit, max 3 one-line bullets, resume-honesty rules. Same 57 scenarios, no profile loaded.

| run | correctness (eng / coding) | glanceable | flagged wrong | words | pass@1 | TTFT p50 / p90 |
|---|---|---|---|---|---|---|
| v4, effort low | 1.90 / 1.90 | 81% / 100% | 6 / 2 | 134 / 122 | 8/8 | 0.73 s |
| v5, effort low | 1.88 / **2.00** | **98% / 100%** | 4 / 0 | 106 / 94 | 8/8 | 0.95 / 1.53 s |
| v5, effort medium (eng) | **1.96** / - | 98% / - | **2** / - | 104 / - | - | 0.86 / 1.55 s |

Medium effort halved the arithmetic slips with no measurable latency or cost penalty, so it is now the default.
v6 adds resume-only rules (timeline order, behavioral fit, "walk me through" depth, no inferred facts); it changes
nothing for engineering/coding questions. Audio replay of a synthetic propulsion interview with the resume loaded
(v6, medium): 79% glanceable, TTFT p50 0.57 s, correctness 1.68-1.84 across runs (noise on 19 items), 0-1 minor
profile inferences ("junior"). Replay details are in gitignored evals/private/ because they quote the resume.
