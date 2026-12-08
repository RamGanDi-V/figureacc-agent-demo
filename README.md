# FigureACC agent demo

An MLLM agent reads a building-code clause (**text + figure**) and expresses it as a
composition of **general atomic BIM tools** in seven stages
(select → filter → relate → measure → construct → aggregate → check). That composition is
saved as a small dataflow graph, which is the computer-processable representation of the
clause: it runs on any IFC model with no language model in the loop.

```
clause text + figure ──► MLLM agent ──► tool calls, run live on the IFC model
                                        n1 select_by_class(IfcDoor)
                                        n2 measure_width(n1, datum=door_face_to_stop)   ← datum from the figure
                                        n3 check_values(n2, >= 815)                      ← threshold from the text
                                     ──► rule graph (JSON)  ──► replay on other models
                                     ──► HTML report: clause, graph, intermediate results, 3D
```

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env            # add OPENROUTER_API_KEY (or ANTHROPIC_API_KEY)
python -m figacc.web            # web demo on http://127.0.0.1:8000
```

### LLM backends

* **OpenRouter** (default in the web page): put `OPENROUTER_API_KEY` in `.env`, or paste the key in the page for one run. The model box lists only models that accept images *and* tool calls (fetched live from OpenRouter, with prices); the default is the best-value pick (newest Gemini Flash; cheapest recommended model otherwise), followed by the newest Claude Sonnet/Opus, Gemini Pro and GPT, then every other model cheapest first. *Other* takes any model id. Requests are routed only to providers that support tools and images (`provider.require_parameters`). CLI and `experiments/ablation.py` default to OpenRouter too: `--backend openrouter` uses `OPENROUTER_MODEL` or the best-value pick; `--backend openrouter:<model id>` picks one.
* **Anthropic API**: `ANTHROPIC_API_KEY`, `--backend anthropic[:model]`.

### Web demo

1. **BIM model**: load the sample or upload an IFC (progress bar for upload and geometry); it shows in the 3D viewer (double-click an element for its name and GUID).
2. **Regulation document**: choose the figure detector, then upload a PDF. *Docling* (default when installed) runs a learned layout model on every page: Egret XLarge is the most accurate of Docling's layout models (Livathinos et al. 2025, arXiv:2509.11720), Heron is several times faster on a CPU; weights download from Hugging Face on first use, and a CUDA GPU is used when PyTorch sees one. *Rules* clusters the PDF's vector drawings with PyMuPDF and needs no model. Either way, crops are rendered by PyMuPDF with the caption included, boxed figures are cut at their frame, and side-by-side panels sharing one caption become one figure. Upload (a progress bar shows the upload, then page by page extraction with figures found and time left); vector drawings and images are clustered into figures and matched to their "Figure ..." captions (ruled tables are skipped). The text is split into clauses at their headings, and each figure is linked to its clauses: (boxed figures, as in the Singapore BCA code, are cut at their frame so a neighbouring figure does not bleed in) by number (Figure 404.2.4.1 → 404.2.4.1, Figure D3D14a → D3D14) and by citation ("... as shown in Figure D3D14a"). Click a clause tag on a figure to load it. Clause ids recognised: ADA/ICC (404.2.3), NCC/BCA 2019 (D2.13) and NCC/BCA 2022 (D3D14, S27C2). You can also add a single figure image.
3. **Clause**: type a section number and press *Find in PDF* to fill the text and preselect the figures whose caption matches; or pick a pilot clause. Edit freely.
4. **Run**: the agent's tool calls appear live as a select → filter → compute → check graph; click a node to see its elements in 3D and its values; element names open in the Model tab. *What the agent gets* chooses text + figure, text only or figure only (text withheld, id and title kept). *Compare text / figure / both* runs all three in parallel and lines up the per-element verdicts, the kept tool chain, the figure share of arguments and agreement with the reference rule; *show graph* loads one condition into the graph view. *Run reference rule* executes the hand-written graph without any LLM, so the page also works with no API key. *Download rule JSON* saves the composed rule.

Both 3D views use **That Open Engine Fragments** (`@thatopen/fragments` 3.6, MIT) on three.js 0.182: the browser
tessellates the IFC with web-ifc (WASM, MPL-2.0) once, converts it to a Fragments file that the server caches next to
the IFC (`webdata/models/<id>.frag`, reused until the IFC changes), and a web worker streams it with culling and LOD,
so large models stay responsive. Item ids are the IFC STEP ids, the same ids the checking tools (IfcOpenShell) report,
so verdict colours and clicks match exactly; overlays from the tools (turning circles, clear-opening regions) are
shifted by the offset web-ifc applies to far-from-origin models. The checking itself still runs on IfcOpenShell geometry.
Vendored builds are in `figacc/web/vendor/` (no Node needed).

The **Model** tab is a separate BIM viewer: spatial tree (project → site → building → storey → spaces and elements by class) with search by name, class, GUID or #id; class visibility; click (Ctrl/Shift for multi) to select; isolate, hide, show all, X-ray, fit, top and 3D views; *Check colours* paints the last verdict. The properties panel shows IFC attributes, the type with its property sets (door lining and panel properties included), occurrence property sets, quantity sets, computed geometry (bounding box, footprint area) and relations (container, aggregate, openings, connections); linked objects are clickable. Keys: F fit, Z fit selection, I isolate, H hide, A show all, X X-ray, Esc clear.

A light/dark switch sits in the header. The **Tools** tab shows usage statistics (every agent run is recorded in `webdata/runs/*/run.json`; filter by source: web runs, ablation runs or the reference rules, by model and by input condition): calls per tool, how many made it into the final rule, errors, argument sources (figure/text/...), common argument choices, the most frequent tool chains and recent runs. It then lists every atomic tool with the schema the agent sees and its source code.
The server binds to 127.0.0.1 only. Keys come from `.env`; a key pasted in the page is used for that run only and is not written to disk.

### Command line

```bash
python samples/make_sample_ifc.py samples/ada_pilot.ifc   # already committed; rebuild if changed

# agent run: interpret clauses and check the model
python -m figacc.cli run --ifc samples/ada_pilot.ifc --clause ADA-404.2.3 ADA-604.2 ADA-603.2.1

# other model via OpenRouter
python -m figacc.cli run --ifc samples/ada_pilot.ifc --clause ADA-604.2 --backend openrouter:google/gemini-2.5-pro

# ablations
python -m figacc.cli run ... --no-figure                       # text only
python -m figacc.cli run ... --text text_without_convention    # figure is the only source of the measuring convention

# replay saved rule graphs, no LLM
python -m figacc.cli replay --ifc samples/ada_pilot.ifc --rule rules/reference/*.json
```

Each `run` writes `runs/<timestamp>/` with `report.html` (opens offline), one
`<clause>.rule.json` per clause (pruned to the nodes the verdict depends on), and the
agent transcript with token usage.

## Tool taxonomy

| Stage | Tools | Typical figure-derived arguments |
|---|---|---|
| 1. Select | `select_by_class` | rare |
| 2. Filter | `filter_by_attribute`, `filter_by_property`, `filter_by_material`, `filter_by_value`, `filter_by_relation`, `combine_sets` | applicability conditions (e.g. "openings more than 610 mm deep") |
| 3. Relate | `relate_nearest`, `relate_container` | which neighbour (rear / side wall) |
| 4. Measure | `measure_width`, `measure_depth`, `measure_distance`, `measure_height`, `measure_area`, `measure_projection`, `measure_layer_thickness`, `measure_openings`, `measure_angle`, `measure_offset`, `measure_length`, `measure_open_edge` | **datum**: which faces or lines a dimension runs between, or which material layers count (carpet pile only vs whole build-up, ADA 302.2) |
| 5. Construct | `construct_free_area`, `construct_turning_space`, `construct_clear_space`, `construct_clear_opening`, `construct_door_rect`, `construct_headroom_region`, `construct_shape`, `place_shape` | **shape, size and placement** of virtual spaces |
| 6. Aggregate | `aggregate` | rare |
| 7. Check | `check_values`, `check_exists`, `check_region_clear`, `combine_checks` | thresholds shown only in the figure |

No tool encodes a clause. Every argument the agent sets carries a **provenance** tag
(`figure`, `text`, `text+figure`, `model_data`, `default`) with a short evidence quote; the
rule graph stores it and reports the share of figure-derived arguments per rule.

## Documents tab and atomic rules

The Documents tab opens the code books in `regulations/sources/` (or an uploaded PDF), lists
clauses, shows all figure crops (with "show on page"), and sends a clause to the Demo tab.

A clause is split into **atomic rules** (format `figureacc.atomicrules/v2`). The unit is
**one obligation = one rule**: a sentence that only says how to measure, or only relaxes a rule,
is not a rule of its own (alone it is not checkable, ADCC N-C-N) but a **slot** of the rule it
governs. Each rule has:

- `obligation_quote`: the verbatim sentence that states the duty (highlighted in the clause text),
- `target`, `property`, `comparison` (operator `>=`, `<=`, `between`, `none`, ..., threshold, unit),
- `measurement`: the verbatim measuring sentence, if any, and the convention in one line,
- `applicability`: the condition under which the rule applies (e.g. "openings more than 610 mm deep"),
- `exceptions`: verbatim quote, effect, `checkable` and an ADCC code (e.g. e1 of 404.2.3 is
  `N-S-D`: renovation status is not in the model),
- `figures`: pairings of a figure panel to a slot (usually `measurement`) with a role:
  F1 redundant, F2 test to geometry, F3 relation, F4 datum, F5 region, F0 not needed.

**BIM-checkability (ADCC v9).** The panel works in two steps. (1) Every sentence of the clause gets a
sentence-level tag: `N-C-S` heading and `N-C-N` no duty give no rule (a measuring sentence is N-C-N and
becomes a slot), `N-A` bundles AND-joined duties and is split, `N-C-R` only points elsewhere, `exception`
relaxes rules, `rule` gives one rule. (2) Each atomic rule carries one ADCC code with a one-line reason:
a checkable leaf (CD data, CG geometric, CT topological) or a not-checkable reason (`N-S-H` human judgement,
`N-S-P` external process or test, `N-S-D` external data, `N-C-R` content in another clause), and optionally
the code it would get from the text alone (`text_only`, e.g. ADA 302.3: CG-D-S from the text, CG-D-D with
the figure). `checkable` follows the code. Rules are grouped into BIM-checkable / not, codes show their
ADCC definition on hover, and the clause and the whole document get counts by N/C and family
(`GET /api/atomic/summary?doc=`). Conventions: AND-joined duties split; a target list joined by "or"
(carpet or carpet tile) stays one rule; an "or" between ways of complying stays inside one rule as a
condition. The taxonomy table is `figacc/data/adcc_v9.json` (from ADCC Taxonomy v9, Ghang Lee's group).
Seeded drafts for review: ADA 302.2, 302.3 and 404.2.3.

Sentences that are not rules are listed under `non_rules` with the reason. All quotes are checked
against the clause text. "Draft with LLM" makes one model call (`figacc/atomic.py`); the draft is
edited by hand and **Confirm** saves it to `rules/atomic/<doc>__<clause>.json` as ground truth.

The agent always gets the **whole clause** (text and all its figures) plus one task: "check only
this requirement" (the obligation sentence). Scoring is per atomic rule, against the reference
graph `rules/reference/<doc>__<clause>__<rule>.rule.json`. "Run in Demo" does the same by hand.
`rules/atomic/ADA-Standards__404.2.3.json` (r1 clear width, r2 deep openings, r3/r4 projections)
is a draft written in this session for review.

## Experiments tab

Pick rules that have a reference graph (pilot clauses, the same clauses with the measuring
sentence removed (`~no-convention`, so only the figure says how to measure), and atomic rules
whose reference was saved from the graph editor with **Save as reference**), conditions (text
only, figure only, text + figure, one-shot), one or more models and repeats. Runs go in the
background (`figacc/experiment.py`, results in `webdata/experiments/<id>/results.json`, CSV
download). The report gives accuracy per condition, a rule by condition table, **what the figure
changed**: for each rule whose accuracy moved between text only and text + figure, the arguments
that differ, their provenance and evidence, and whether the figure value matches the reference.
It also gives the mean gain by figure role (F1-F5 from the confirmed atomic rules).

## Visual check tab (separate mode, for a follow-up study)

Not part of the tool-composition experiments and not a condition there. The vision model gets the
clause (text, figures or both) and orthographic drawings of the target elements you tick, rendered
from the IFC model by `figacc/snapshot.py`: plan (horizontal cut, default 1 m above the lowest
target), section (vertical cut, cut elements filled, material layers of horizontal elements drawn and
listed) or elevation, with millimetre ticks, a scale bar, overall dimensions and tags T1, T2, ....
It may ask for more drawings with one generic tool, `render_view` (view, cut position, zoom window),
and then submits one verdict per target (pass / fail / not_applicable / cannot_tell) with what it read
from the drawings. It has no measuring or checking tools. "Draw" previews a drawing without a model.

Every run is logged under `webdata/visual/<run id>/`: `prompt.txt`, `drawings/*.png`, `transcript.json`
and `run.json` (targets, drawings with their parameters, verdicts, token use). From Python:
`figacc.visual.run_visual(model, clause, target_ids, backend, out_dir)`.

## Graph editor

The Demo tab shows the rule graph as a data-flow diagram: each node has named input ports on the
left and one output port on the right, and each wire carries a result (elements, pairs, values,
regions or checks, colour-coded) into a named input of the next tool, labelled with what passed
along it (e.g. "3 values, 710–860 mm"). Click a wire to see that data. Dots before each argument
show where its value came from (figure, text, model data, default, or by hand).

Press **Edit graph** to drag a wire from an output to an input (ports are type-checked, loops
refused), pull a wire off an input to unplug it, change arguments, add or delete tools, mark the
verdict outputs, and **Run graph** to execute the edited graph without any language model
(`POST /api/replay` with `rule`). Values set by hand get the provenance source `manual`.
**New blank** composes a rule from scratch (a human baseline). Ctrl+Z undoes, Delete removes the
selected node.

## Composition modes and ablations

* `--mode interactive` (default): each tool runs when called; the agent sees counts and values and can fix its chain.
* `--mode oneshot`: the agent plans the whole chain without seeing any result; it runs after submission.
  This isolates "composition during execution" from one-shot function composition (e.g. Zheng et al. 2026).
* `--inputs text+figure|text|figure`, `--no-figure`, `--text text_without_convention`: modality ablations (`figure` withholds the clause text).

`experiments/ablation.py` runs clauses × conditions × backends × repeats, compares verdicts with
the reference graphs and writes `results.csv` (agreement, figure share of arguments, tokens).

## Pieces

| Path | What |
|---|---|
| `figacc/tools.py` | Atomic tools. Add a tool with the `@tool` decorator; the agent sees it automatically. |
| `figacc/agent.py` | Agent loop. Every call is executed at once, so the agent plans on real intermediate results. |
| `figacc/graph.py` | Rule graph format (`figureacc.rulegraph/v1`) and the deterministic executor. |
| `figacc/llm.py` | Backends: Claude (Anthropic SDK) and OpenRouter (OpenAI-compatible). |
| `figacc/report.py` | Self-contained HTML report (three.js inlined, MIT). |
| `figacc/web/vendor/` | Browser viewer builds: three.js 0.182, Fragments 3.6.1 + web-ifc 0.0.81 bundled with esbuild, the Fragments worker, web-ifc WASM, licences. |
| `figacc/docs.py` | PDF figure extraction and clause lookup by section number. |
| `figacc/web/` | Local web app (FastAPI + one HTML page). |
| `regulations/ada2010/` | Pilot clauses and figure slots. |
| `samples/make_sample_ifc.py` | Builds the test model with deliberate pass/fail cases. |
| `rules/build_reference.py`, `rules/reference/` | Hand-written reference graphs with provenance (expert baseline). |
| `experiments/ablation.py` | Ablation runner (figure, text variant, one-shot vs interactive). |

## Pilot clauses and expected results on `samples/ada_pilot.ifc`

| Clause | Expected | Why it is interesting |
|---|---|---|
| ADA 404.2.3 door clear width ≥ 815 mm | D-A fail, D-B pass, **D-C fail** | D-C passes (850) if measured between the frame linings, fails (810) if measured from the face of the open door to the stop as Figure 404.2.3 shows. |
| ADA 604.2 WC centreline 405–455 mm from side wall | WC-A fail (550), WC-B pass (430) | Relate stage picks the side wall, not the rear one; Figure 604.2 shows the centreline datum. |
| ADA 603.2.1 / 304.3.1 turning circle ≥ 1525 mm | Toilet A fail, Toilet B pass | Construct stage: free area minus fixtures, then place the circle. 304.3 allows knee/toe clearance (`ignore_obstacles_above_mm`). |
| ADA 404.2.4.1 maneuvering clearance, front approach, pull side | D-A fail (vanity in the space), D-B, D-C pass | Table gives 1525 / 455 mm; Figure 404.2.4.1(a) says where the rectangle sits (swing side, beyond the latch, from the door face). |

## Checked on real code books

`regulations/sources/` holds the ADA 2010 Standards (255 pages) and the Singapore BCA Code on Accessibility 2025 (116 pages). With the rule-based detector every captioned figure is found (ADA 134 figure numbers, BCA 81), each crop includes its full caption and none runs into another figure's caption; `tests/test_docs.py::test_real_code_books` keeps it that way. Known leftovers: ADA advisory boxes printed directly above a figure stay in the crop; figures split over two pages give one crop per page.

## Reporting a bad figure crop

`python -m figacc.docs debug <file.pdf> <page> [pymupdf|docling]` writes `debug_page<N>.png` next to the PDF: captions in blue, drawing clusters in red, frame boxes in green, final crops in orange, plus a JSON summary. Send that image when a crop looks wrong.

## Tests

```bash
pytest -q   # reference graphs + agent loop with a scripted backend, no API key needed
```

## Figure ablation pilots

`experiments/text_vs_figure.py --rule <clause>#<rule>` runs one atomic rule, text only vs text + linked figure,
for several models and repeats, against the reference graph on the rule's sample IFC (Advisory text excluded).
Pilots so far, each with a `REPORT.md` under `experiments/<clause>_runs/`:

| clause | sample | figure effect |
|---|---|---|
| ADA 302.2 r4 carpet pile | `ada_pilot.ifc` | ceiling (`experiments/ar4_runs`) |
| ADA 302.3 openings | `ada_pilot.ifc` | ceiling |
| ADA 604.5.1 side wall grab bar | `ada_grabbars.ifc` | datum (flange centres): 0/24 → 10–12/24 |
| ADA 307.4 vertical clearance | `ada_headroom_*.ifc` | AR3 leading edge: 18/24 → 24/24 |
| ADA 304.3.2 T-shaped turning space | `ada_turning.ifc` | ceiling |
| ADA 404.2.4.1 door maneuvering clearances | `ada_doors.ifc` | ceiling |

The experiment design diagram is in `experiments/design/` (`build_design.js` → `experiment-design.pptx`).

### Showcase in the web demo

The Demo tab opens with a **Showcase** card: three curated pilot cases (604.5.1 AR3, 307.4 AR3, 304.3.2), each with the reference graph and one stored text-only and one stored text + figure rule graph, replayed on the sample model without any LLM call. "All runs" opens the full pilot results in the Experiments tab (marked with a star). Data: `showcase/` (rebuilt by `python experiments/build_showcase.py`); click-through script: `showcase/DEMO_SCRIPT.md`. "Visual check" opens stored visual-check runs of the same cases (`showcase/visual/`, recorded once with `python experiments/build_visual_showcase.py`).
