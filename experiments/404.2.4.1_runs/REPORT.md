# ADA 404.2.4.1 maneuvering clearances: text only vs text + Figure 404.2.4.1

2026-12-08. 3 table rows × 4 models × 2 conditions × 6 runs = 144 runs, interactive, max 25 steps.
Both conditions get the clause sentence and the full Table 404.2.4.1 with its footnotes (as text). The figure condition adds both figure pages (11 panels).

## Setup
Atomic rules (one table row each):
- AR1: front approach, pull side, 1525 / 455
- AR2: hinge approach, pull side, 1525 / 915 **or** 1370 / 1065
- AR3: latch approach, push side, 1065 / 610, and 1220 when a closer is provided (note 4)

Sample `samples/ada_doors.ifc`: six 915 doors and cabinets.

| door | obstacle | AR1 | AR2 | AR3 |
|---|---|---|---|---|
| D-1 | none | P | P | P |
| D-2 | pull side, in front of the doorway | F | F | P |
| D-3 | pull side, beyond the hinge side | P | P | P |
| D-4 | pull side, beyond the latch side, deep | P | P | P |
| D-5 | push side, in front of the doorway, closer | P | P | F |
| D-6 | push side, beyond the latch side | P | P | F |

Traps:
- Figure-only: the clearance spans the full doorway plus the extension beyond the latch. A strip only beyond the latch misses D-2 (AR1, AR2) and D-5 (AR3).
- Text traps: D-3 (hinge side), D-4 (AR2 alternative 54/42), D-5 (closer footnote).

New generic tools:
- `construct_door_rect(anchors, side, from_ref, from_mm, to_ref, to_mm, depth_mm)`: along the doorway from (hinge or latch jamb + offset) to (hinge or latch jamb + offset), depth from the wall face. Extent and position are open arguments.
- `combine_checks(a, b, any|all)`: for OR alternatives.
- The older `construct_clear_space` was hidden in both conditions for these runs, because its description assumes the full-doorway rectangle.

## Results (all verdicts correct, text → text+figure)

| rule | Gemini | GPT | Sonnet | Qwen | pooled |
|---|---|---|---|---|---|
| AR1 front / pull | 6→6 | 6→6 | 6→6 | 6→6 | 24→24 |
| AR2 hinge / pull | 6→6 | 6→6 | 6→6 | 5→5 | 23→23 |
| AR3 latch / push | 6→6 | 6→6 | 6→6 | 4→3 | 22→21 |

The only errors are Qwen's, and they occur in both conditions:
- AR3: 2 runs per condition built only the strip beyond the latch (`latch_jamb+0 .. latch_jamb+610`), so D-5 was a false compliance. One text+figure run stopped without submitting.
- AR2: 1 run per condition used only the 60/36 alternative, so D-4 was a false violation.

## Reading
- Ceiling. Gemini, GPT and Sonnet place the rectangle over the full doorway plus the extension beyond the latch without the figure. The table's "parallel to doorway (beyond latch side unless noted)" and common knowledge of door clearances are enough.
- Qwen's strip-only error is the figure-only trap, but the figure did not fix it (2/6 in both conditions).
- With 302.2, 302.3 and 304.3.2, this is a fourth ceiling: when the text names the quantities and the layout is widely known, the figure restates (R).
