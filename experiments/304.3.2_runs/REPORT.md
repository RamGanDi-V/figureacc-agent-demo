# ADA 304.3.2 T-shaped turning space: text only vs text + Figure 304.3.2

2026-12-08. 4 models × 2 conditions × 6 runs = 48 runs, interactive, max 25 steps. Full clause text in both conditions (the knee/toe sentence stays in the text; it is not a rule here).

## Setup
- AR1: a T-shaped space (Figure 304.3.2) fits clear of obstructions in each room. The atomic rule is in `rules/atomic/ADA-Standards__304.3.2.json`.
- Sample `samples/ada_turning.ifc`. Expected verdicts:
  - R-1: 1600 × 1600 → P
  - R-2: 1600 × 1600 with cabinets in the lower corners → P (trap: the 1525 square does not fit)
  - R-3: alcove with base < 610 → F
  - R-4: corridor 1450 → F
  - R-5: 950 corridor with a branch → P (trap: needs rotation; the square and the "12/24 = surrounding clearance" reading do not fit)
- New generic tools: `construct_shape(vertices_mm)`, where the agent gives the polygon corners itself (no T tool, no shape enum), and `place_shape(regions, shape, rotation_step_deg, step_mm)`, a position and rotation search inside the free area.
- Key argument: the polygon is the T of the figure (1525 envelope, area 1525² − 2·305·610, any position, rotation or mirror).

## Results

| model | text only | text + figure |
|---|---|---|
| Gemini 3.8 Flash | 6/6 | 6/6 |
| GPT-6.2 Sol | 6/6 | 6/6 |
| Claude Sonnet 5.5 | 6/6 | 6/6 |
| Qwen4 35B-A3B | 6/6 | 4/6 (2 runs stopped without submitting) |
| pooled | **24/24** | 22/24 (p = 0.49) |

Text only, every model built the T correctly (key argument 23/24), several mirrored it upside down. No false compliance and no false violation.

## Reading
- Ceiling. The text pins the T: "within a 60 square" plus "arms and base 36 wide" leaves 12 = (60 − 36)/2 and 24 = 60 − 36, and the T-turn is widely published, so prior knowledge fills the rest.
- As with 302.2 and 302.3, the figure restates what the text and priors already give (R). It adds nothing measurable here.
- This is the expected contrast to 604.5.1 and 307.4 AR3, where the figure carries a datum the text does not name.
