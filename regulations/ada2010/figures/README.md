Put the official 2010 ADA Standards figure images here (PNG or JPG), named as in
`../clauses.yaml`:

| File | Figure |
|---|---|
| `fig_404_2_3.png` | Figure 404.2.3 Clear Width of Doorways |
| `fig_604_2.png` | Figure 604.2 Water Closet Location |
| `fig_304_3.png` | Figure 304.3 Size of Turning Space |
| `fig_404_2_4_1.png` | Figure 404.2.4.1 Maneuvering Clearances at Manual Swinging Doors and Gates, panel (a) |

Source: https://www.access-board.gov/ada/ (U.S. federal work). Crop each figure with its
caption. If a file is missing, the agent runs text-only and the report says so.

Or upload the ADA PDF in the web demo: it extracts the figures and links them to these clauses.

2026-12-07: `fig_404_2_3.png`, `fig_604_2.png` and `fig_404_2_4_1.png` are crops made by the
figure extractor from `regulations/sources/ADA-Standards.pdf` (DOJ edition). That edition has no
Figure 304.3 (circular turning space; only Figure 304.3.2 T-shaped), so `fig_304_3.png` stays
missing and ADA-603.2.1 runs without a figure. `fig_404_2_4_1.png` is the first page of the figure
(front and hinge-side approaches), not panel (a) alone.
