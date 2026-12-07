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
cp .env.example .env            # add ANTHROPIC_API_KEY (and OPENROUTER_API_KEY if wanted)
python -m figacc.web            # web demo on http://127.0.0.1:8000
```

### Web demo

1. **BIM model**: load the sample or upload an IFC; it shows in the 3D viewer (double-click an element for its name and GUID).
2. **Regulation document**: upload a PDF; vector drawings and images are clustered into figures and matched to their "Figure ..." captions (ruled tables are skipped). The text is split into clauses at their headings, and each figure is linked to its clauses: by number (Figure 404.2.4.1 → 404.2.4.1, Figure D3D14a → D3D14) and by citation ("... as shown in Figure D3D14a"). Click a clause tag on a figure to load it. Clause ids recognised: ADA/ICC (404.2.3), NCC/BCA 2019 (D2.13) and NCC/BCA 2022 (D3D14, S27C2). You can also add a single figure image.
3. **Clause**: type a section number and press *Find in PDF* to fill the text and preselect the figures whose caption matches; or pick a pilot clause. Edit freely.
4. **Run**: the agent's tool calls appear live as a select → filter → compute → check graph; click a node to see its elements in 3D and its values. *Run reference rule* executes the hand-written graph without any LLM, so the page also works with no API key. *Download rule JSON* saves the composed rule.

A light/dark switch sits in the header. The **Tools** tab lists every atomic tool with the schema the agent sees and its source code.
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
| 2. Filter | `filter_by_attribute`, `filter_by_property`, `filter_by_relation` | applicability conditions |
| 3. Relate | `relate_nearest` | which neighbour (rear / side wall) |
| 4. Measure | `measure_width`, `measure_distance`, `measure_height`, `measure_area` | **datum**: which faces or lines a dimension runs between |
| 5. Construct | `construct_free_area`, `construct_turning_space`, `construct_clear_space` | **shape, size and placement** of virtual spaces |
| 6. Aggregate | `aggregate` | rare |
| 7. Check | `check_values`, `check_exists`, `check_region_clear` | thresholds shown only in the figure |

No tool encodes a clause. Every argument the agent sets carries a **provenance** tag
(`figure`, `text`, `text+figure`, `model_data`, `default`) with a short evidence quote; the
rule graph stores it and reports the share of figure-derived arguments per rule.

## Composition modes and ablations

* `--mode interactive` (default): each tool runs when called; the agent sees counts and values and can fix its chain.
* `--mode oneshot`: the agent plans the whole chain without seeing any result; it runs after submission.
  This isolates "composition during execution" from one-shot function composition (e.g. Zheng et al. 2026).
* `--no-figure`, `--text text_without_convention`: figure ablations.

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

## Tests

```bash
pytest -q   # reference graphs + agent loop with a scripted backend, no API key needed
```
