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
