"""Visual comparison check: regulation figure(s) next to drawings of the BIM elements.

A separate mode from tool composition (prepared for a follow-up study). The vision model gets the
clause (text and/or figures) and orthographic drawings of chosen target elements rendered from the
IFC model (plan, section, elevation, with millimetre ticks and overall dimensions; see
snapshot.py). It may ask for more drawings with one generic tool, render_view, and then judges
each target by comparing what it sees with the figure. No measuring or checking tools are given.

Every run is logged: the prompt, every drawing (PNG + what it shows), the transcript and the
verdicts, under <out>/<run id>/.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from .llm import Backend
from .model import Model
from .snapshot import VIEWS, describe, render

SYSTEM = """You are a building-code compliance engineer. You check BIM elements against one regulation \
clause by looking at drawings, not by running measurement tools.

You get the clause (its text, its figure(s), or both) and orthographic drawings of the target elements \
rendered from the IFC building model. Targets are tagged T1, T2, ... in every drawing. The drawings \
follow architectural conventions: elements cut by the plane are filled dark (targets: orange), elements \
beyond the cut are light silhouettes with their visible edges, the frame has millimetre ticks from its \
lower-left corner, a scale bar, and the overall extents of each target are dimensioned in mm. In \
sections, material layers of horizontal targets are drawn and listed in the legend.

How to work:
1. Read the clause and its figure(s): what is required, of which elements, measured how (which faces, \
lines or regions the figure dimensions), and in which view the figure shows it.
2. Ask for the drawings you need with render_view: choose the view type that matches the figure \
(plan, section, elevation), where to cut, and zoom in (window_mm) until the feature is large enough to \
read. Several targets can share one drawing.
3. Compare each target with the figure. Read values off the ticks, dimensions and legend; say what you \
read and how. If a drawing cannot show what the rule needs, say so and use cannot_tell.
4. Finish with submit_verdicts: one verdict per target."""

RENDER = {
    "name": "render_view",
    "description": "Render an orthographic drawing of some target elements and their surroundings from the IFC model. Returns the image.",
    "input_schema": {
        "type": "object",
        "properties": {
            "targets": {"type": "array", "items": {"type": "string"}, "description": "Target tags to draw and dimension, e.g. ['T1', 'T3']."},
            "view": {"type": "string", "enum": list(VIEWS), "description": "plan = horizontal cut seen from above; section = vertical cut; elevation = vertical projection without a cut."},
            "along": {"type": "string", "enum": ["x", "y"], "description": "Section and elevation only: the cut plane runs parallel to this model axis. 'x': plane Y = cut_mm, looking toward +Y. 'y': plane X = cut_mm, looking toward +X."},
            "cut_mm": {"type": "number", "description": "Plan: absolute Z of the cut (default 1000 mm above the lowest target). Section: Y (along x) or X (along y) of the plane (default through the targets' centre)."},
            "window_mm": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2, "description": "Width and height of the drawn area in mm (image right x up). Smaller = zoomed in. Default: the targets plus a margin."},
            "center_mm": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2, "description": "Centre of the window in view coordinates (image right, image up), absolute model mm. Default: the targets' centre."},
            "labels": {"type": "string", "enum": ["targets", "all"], "description": "'all' also writes the names of the surrounding elements."},
        },
        "required": ["targets", "view"],
        "additionalProperties": False,
    },
}

SUBMIT = {
    "name": "submit_verdicts",
    "description": "Finish: one verdict per target, with what you read from the drawings and the figure.",
    "input_schema": {
        "type": "object",
        "properties": {
            "verdicts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "target": {"type": "string", "description": "Tag, e.g. T1."},
                        "verdict": {"type": "string", "enum": ["pass", "fail", "not_applicable", "cannot_tell"]},
                        "observed": {"type": "string", "description": "What you read from the drawing(s), with values and the drawing it came from."},
                        "reason": {"type": "string", "description": "How the observation compares with the clause and its figure."},
                    },
                    "required": ["target", "verdict", "observed", "reason"],
                    "additionalProperties": False,
                },
            },
            "interpretation": {"type": "string", "description": "What the clause requires, as you applied it, in 2-5 sentences."},
            "figure_findings": {"type": "string", "description": "What you took from the regulation figure(s) and how you matched it to the drawings. 'none' if no figure."},
            "limitations": {"type": "string", "description": "What the drawings could not show, if anything."},
        },
        "required": ["verdicts", "interpretation", "figure_findings", "limitations"],
        "additionalProperties": False,
    },
}


@dataclass
class VisualRun:
    id: str
    out: Path
    targets: dict[str, dict]
    snapshots: list[dict] = field(default_factory=list)
    transcript: list[dict] = field(default_factory=list)
    usage: list[dict] = field(default_factory=list)
    result: dict = field(default_factory=dict)


def _tags(model: Model, ids: list[int]) -> dict[str, dict]:
    return {f"T{n}": {"id": i, "name": model.element(i).Name, "class": model.element(i).is_a()} for n, i in enumerate(ids, 1)}


def run_visual(
    model: Model,
    clause: dict,
    targets: list[int],
    backend: Backend,
    out_dir: Path,
    inputs: str = "text+figure",
    first_views: tuple[str, ...] = ("plan",),
    max_steps: int = 12,
    max_drawings: int = 16,
    run_id: str | None = None,
    on_event=None,
) -> VisualRun:
    """clause: {id, title, text, task?, figures: [{caption}], figure_paths: [Path]}.
    inputs: 'text+figure', 'figure' (text withheld) or 'text' (figures withheld)."""
    if inputs not in ("text+figure", "figure", "text"):
        raise ValueError("inputs must be 'text+figure', 'figure' or 'text'")
    if not targets:
        raise ValueError("Pick at least one target element.")
    emit = on_event or (lambda e: None)
    rid = run_id or time.strftime("%Y%m%d-%H%M%S")
    out = Path(out_dir) / rid
    (out / "drawings").mkdir(parents=True, exist_ok=True)
    tags = _tags(model, targets)
    tag_of = {v["id"]: k for k, v in tags.items()}
    run = VisualRun(rid, out, tags)

    figures = [Path(p) for p in clause.get("figure_paths", []) if Path(p).exists()] if inputs != "text" else []
    if inputs == "figure" and not figures:
        raise RuntimeError("Figure-only needs at least one figure.")
    caps = [f.get("caption", "") for f, p in zip(clause.get("figures", []), clause.get("figure_paths", [])) if Path(p) in figures]

    def draw(args: dict) -> tuple[str, bytes | None]:
        if len(run.snapshots) >= max_drawings:
            return f"ERROR: drawing limit ({max_drawings}) reached; submit your verdicts.", None
        want = [t for t in args.get("targets", []) if t in tags]
        if not want:
            return f"ERROR: no known target in {args.get('targets')}; tags are {', '.join(tags)}.", None
        try:
            snap = render(model, [tags[t]["id"] for t in want], view=args.get("view", "plan"), along=args.get("along", "x"), cut_mm=args.get("cut_mm"),
                          window_mm=args.get("window_mm"), center_mm=args.get("center_mm"), labels=args.get("labels", "targets"), tags=tag_of)
        except Exception as e:  # bad window, no geometry: the model can try again
            return f"ERROR: {e}", None
        k = len(run.snapshots) + 1
        name = f"d{k:02d}-{snap.meta['view']}.png"
        (out / "drawings" / name).write_bytes(snap.png)
        text = f"Drawing D{k}: " + describe(snap.meta)
        rec = {"n": k, "file": name, "args": args, "meta": snap.meta, "text": text}
        run.snapshots.append(rec)
        emit({"type": "drawing", **rec})
        return text, snap.png

    # first drawings, sent with the prompt
    first = [draw({"targets": list(tags), "view": v}) for v in first_views]
    first_imgs = [png for _, png in first if png]
    body = clause.get("text", "").strip() if inputs != "figure" else "(The clause text is withheld. Use the figure(s).)"
    task = ""
    if clause.get("task"):
        task = "\n\nCheck only this requirement of the clause:\n" + (f"\"{clause.get('task_title') or 'one requirement'}\"" if inputs == "figure" else clause["task"].strip())
    prompt = (
        f"Clause {clause.get('id', '')} - {clause.get('title', '')}\n\n{body}{task}\n\n"
        + (f"Images 1-{len(figures)} are the regulation figure(s):\n" + "\n".join(f"- {c}" for c in caps) + "\n\n" if figures else "No regulation figure is given.\n\n")
        + "Targets to judge:\n" + "\n".join(f"- {t}: {v['name']} ({v['class']}, #{v['id']})" for t, v in tags.items()) + "\n\n"
        + (f"The next {len(first_imgs)} image(s) are BIM drawings: " + " ".join(t for t, png in first if png) if first_imgs else "No BIM drawing yet; ask for one with render_view.")
    )
    (out / "prompt.txt").write_text(prompt, encoding="utf-8")
    backend.start(SYSTEM, prompt, figures + first_imgs, [RENDER, SUBMIT])
    run.transcript.append({"role": "user", "text": prompt, "figures": [p.name for p in figures], "drawings": [s["file"] for s in run.snapshots]})
    meta = {"clause": clause.get("id"), "title": clause.get("title"), "inputs": inputs, "backend": backend.name, "model": getattr(backend, "model", None),
            "figures": [p.name for p in figures], "targets": tags, "started": time.strftime("%Y-%m-%d %H:%M:%S")}

    def save():
        (out / "run.json").write_text(json.dumps({**meta, "drawings": run.snapshots, "result": run.result, "usage": run.usage}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        (out / "transcript.json").write_text(json.dumps(run.transcript, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    try:
        for _ in range(max_steps):
            turn = backend.step()
            run.usage.append(turn.usage)
            if turn.text:
                run.transcript.append({"role": "assistant", "text": turn.text})
                emit({"type": "text", "text": turn.text})
            if turn.done:
                raise RuntimeError("The model stopped without calling submit_verdicts.")
            results, submitted = [], False
            for call in turn.calls:
                if call.name == "render_view":
                    text, png = draw(call.args)
                    results.append((call.id, text, text.startswith("ERROR"), [png] if png else []))
                    run.transcript.append({"role": "tool", "name": call.name, "args": call.args, "result": text})
                elif call.name == "submit_verdicts":
                    v = call.args.get("verdicts", [])
                    missing = [t for t in tags if t not in {x.get("target") for x in v}]
                    if missing:
                        results.append((call.id, f"ERROR: no verdict for {', '.join(missing)}.", True))
                        continue
                    run.result = {**call.args, "verdicts": [{**x, **tags.get(x["target"], {})} for x in v if x.get("target") in tags]}
                    run.transcript.append({"role": "tool", "name": call.name, "args": call.args})
                    results.append((call.id, "Verdicts recorded.", False))
                    submitted = True
                else:
                    results.append((call.id, f"ERROR: unknown tool {call.name}", True))
            backend.add_results(results)
            if submitted:
                meta["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
                emit({"type": "verdicts", **run.result})
                return run
        raise RuntimeError(f"No verdicts within {max_steps} steps.")
    except Exception as e:
        meta["error"] = str(e)
        raise
    finally:
        save()


def list_runs(out_dir: Path) -> list[dict]:
    rows = []
    for p in sorted(Path(out_dir).glob("*/run.json"), reverse=True):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        v = (d.get("result") or {}).get("verdicts", [])
        rows.append({"id": p.parent.name, "clause": d.get("clause"), "model": d.get("model") or d.get("backend"), "inputs": d.get("inputs"), "started": d.get("started"),
                     "targets": len(d.get("targets", {})), "drawings": len(d.get("drawings", [])), "error": d.get("error"),
                     "counts": {k: sum(1 for x in v if x.get("verdict") == k) for k in ("pass", "fail", "not_applicable", "cannot_tell")}})
    return rows
