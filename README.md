# FigureACC agent demo

An MLLM agent reads a building-code clause (**text + figure**) and expresses it as a
composition of **atomic BIM tools** (select → filter → compute → check). That composition is
saved as a small dataflow graph, which is the computer-processable representation of the
clause: it runs on any IFC model with no language model in the loop.

```
clause text + figure ──► MLLM agent ──► tool calls, run live on the IFC model
                                        n1 select_by_class(IfcDoor)
                                        n2 compute_door_clear_width(n1, door_face_and_stop)
                                        n3 check_values(n2, >= 815)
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
| `rules/reference/` | Hand-written reference graphs (expert baseline for evaluation). |

## Pilot clauses and expected results on `samples/ada_pilot.ifc`

| Clause | Expected | Why it is interesting |
|---|---|---|
| ADA 404.2.3 door clear width ≥ 815 mm | D-A fail, D-B pass, **D-C fail** | D-C passes (850) if measured between the frame linings, fails (810) if measured from the face of the open door to the stop as Figure 404.2.3 shows. |
| ADA 604.2 WC centreline 405–455 mm from side wall | WC-A fail (550), WC-B pass (430) | "Side wall" vs rear wall has to be resolved from geometry; Figure 604.2 shows which. |
| ADA 603.2.1 / 304.3.1 turning circle ≥ 1525 mm | Toilet A fail, Toilet B pass | Obstacles must be subtracted; 304.3 allows knee/toe clearance, which the current tool does not model (reported as a limitation). |

## Tests

```bash
pytest -q   # reference graphs + agent loop with a scripted backend, no API key needed
```
