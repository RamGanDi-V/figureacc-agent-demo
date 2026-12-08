# ADA 307.4 Vertical Clearance: text only vs text + Figure 307.4

2026-12-08. 4 models (gemini-3.8-flash, gpt-6.2-sol, claude-sonnet-5.5, qwen4-35b-a3b) × 2 conditions × 6 runs per rule, 144 runs, interactive, max 25 steps.
Advisory excluded (307.4 has none). The text-only condition gets the same tools and the full clause text.

## Setup
- AR1 (control): vertical clearance ≥ 2030; door closers and stops ≥ 1980 (exception). Sample `samples/ada_headroom_overhead.ifc`: D-1 duct 2100 P, B-2 beam 1950 F, DC-3 door closer 1990 P (exception), SG-4 sign 2000 F.
- AR2: barrier where clearance < 2030. Sample `samples/ada_headroom_stairs.ifc`, stairs S-1..S-5. The 2030 line is 3760 from the stair foot. S-2 guardrail ends 600 short (F), S-5 has no barrier (F).
- AR3: barrier leading edge ≤ 685, datum = top of the upper rail (user decision, as in the figure). GR-1, GR-2 680 P; GR-3 900 F; GR-4 710 F (rail underside 660). Measured to the barrier's bottom (posts on the floor, 0), GR-3 and GR-4 flip to pass.
- New generic tools: `construct_headroom_region(spaces, obstacles, height_mm)` and `measure_open_edge(regions, obstacles, tolerance_mm)`. `measure_height(datum = top | bottom | extent)` already existed.
- Reference graphs: `rules/reference/ADA-Standards__307.4__r{1,2,3}.rule.json`.

## Results (all verdicts correct, text → text+figure, of 6; pooled of 24; Fisher two-sided)

| rule | Gemini | GPT | Sonnet | Qwen | pooled | p |
|---|---|---|---|---|---|---|
| AR1 control | 1→0 (7 runs hit 25 steps) | 3→5 | 6→6 | 5→3 | 15→14 | 1.0 |
| AR2 barrier extent | 6→6 | 6→6 | 5→6 | 1→3 | 18→21 | 0.46 |
| AR3 leading edge | 6→6 | 6→6 | **4→6** | **2→6** | **18→24** | **0.022** |

AR3, key argument `datum = top`: 18/24 → 24/24 (p = 0.022). Text-only errors:
- Sonnet chose `bottom` in 2 runs.
- Qwen chose `bottom` in 1 run and failed with a tool-argument error (`"<="` sent with quotes) in 3 runs.
- Without the 3 failed runs: 18/21 → 24/24, p = 0.09.
- Every wrong datum gives false compliance on GR-3 and GR-4. With the figure, every model chose `top`.

AR2: near ceiling. GPT, Gemini and Sonnet build the headroom region and close its outline with walls and rails. Qwen without the figure mostly measured the distance from the stair to the nearest rail (`relate_nearest > measure_distance`), which passes S-2.

AR1 (control): no figure effect, as expected. The errors are about which elements count as overhead.
- GPT builds headroom regions, and D-1 (2100) then has no verdict.
- Gemini runs out of steps.
- Qwen misses DC-3.

## Reading
- The figure fixes the datum the text calls "leading edge". Models that read "leading edge" as the lowest edge (as in 307.2) measure the bottom of the barrier; the figure's 27 max dimension ends at the top of the rail.
- GPT and Gemini already choose the top without the figure (ceiling). The effect comes from Sonnet and Qwen, the reverse of 604.5.1, where only GPT and Gemini read the figure.
- AR2's extent ("up to the 2030 line") is mostly recoverable from the text plus a region tool.
