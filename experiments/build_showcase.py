"""Build the demo showcase from the stored pilot runs (no LLM calls).

Writes
  showcase/experiments/<id>/results.json  pilot runs in the web Experiments format
  showcase/cases.json                     curated cases for the Demo tab: clause, figure, sample,
                                          and one stored text-only and one text+figure rule graph
  regulations/ada2010/figures/fig_*.png   the figures of the showcase clauses

Usage: python experiments/build_showcase.py
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from figacc.experiment import verdicts  # noqa: E402
from figacc.graph import RuleGraph  # noqa: E402
from figacc.model import Model  # noqa: E402
import text_vs_figure as tvf  # noqa: E402

OUT = ROOT / "showcase"
FIGOUT = ROOT / "regulations" / "ada2010" / "figures"
SRCFIG = ROOT / "webdata" / "docs" / "src-ada-standards-pymupdf" / "figures"

# Experiments: (id, name, [(rule key in text_vs_figure.RULES, run folder)])
EXPERIMENTS = [
    ("showcase-1-604.5.1", "Showcase 1 · 604.5.1 side-wall grab bar (figure flips the verdict)",
     [("604.5.1#r1", "604.5.1_runs/main_r1"), ("604.5.1#r2", "604.5.1_runs/main_r2"), ("604.5.1#r3", "604.5.1_runs/main_r3")]),
    ("showcase-2-307.4", "Showcase 2 · 307.4 vertical clearance (figure fixes the 'leading edge' datum)",
     [("307.4#r1", "307.4_runs/main_r1"), ("307.4#r2", "307.4_runs/main_r2"), ("307.4#r3", "307.4_runs/main_r3")]),
    ("showcase-3-ceiling", "Showcase 3 · ceiling cases (text already enough)",
     [("304.3.2#r1", "304.3.2_runs/main_r1"), ("404.2.4.1#r1", "404.2.4.1_runs/main_r1"), ("404.2.4.1#r2", "404.2.4.1_runs/main_r2"),
      ("404.2.4.1#r3", "404.2.4.1_runs/main_r3"), ("302.3#r1", "302.3_runs/main_r1"), ("302.3#r2", "302.3_runs/main_r2")]),
]

# Demo-tab cases: one stored run per condition, picked by model and correctness.
CASES = [
    {"id": "604.5.1#r3", "experiment": "showcase-1-604.5.1", "run": "604.5.1_runs/main_r3", "pick_model": "openai/gpt-6.2-sol",
     "title": "604.5.1 AR3 · grab bar far end ≥ 1370 from the rear wall",
     "headline": "Figure flips the verdict. Text only: 0/24 correct, text + figure: 12/24 (p = 0.0001).",
     "story": "The text says 'the far end of the grab bar'. Without the figure every model measures to the physical end of the bar, "
              "which is longer than the dimension in the figure, and GB-2 and GB-4 pass (false compliance). The figure's dimension line ends "
              "at the centre of the far mounting flange; GPT and Gemini read that and choose point = farthest_support.",
     "key": "measure_offset · point: text only farthest_point → with figure farthest_support (reference)",
     "figure": ("p164_f63.png", "fig_604_5_1.png", "Figure 604.5.1 Side Wall Grab Bar at Water Closets")},
    {"id": "307.4#r3", "experiment": "showcase-2-307.4", "run": "307.4_runs/main_r3", "pick_model": "anthropic/claude-sonnet-5.5",
     "title": "307.4 AR3 · barrier leading edge ≤ 685 above the floor",
     "headline": "Figure fixes the datum. Text only: 18/24 correct, text + figure: 24/24 (p = 0.022).",
     "story": "'Leading edge' is read as the lowest edge (as in 307.2) by Sonnet and Qwen without the figure, so they measure the barrier's "
              "bottom (0 mm, posts on the floor) and GR-3 and GR-4 pass. The figure's 27 in max dimension ends at the top rail; with it every "
              "model chooses datum = top.",
     "key": "measure_height · datum: text only bottom → with figure top (reference)",
     "figure": ("p112_f18.png", "fig_307_4.png", "Figure 307.4 Vertical Clearance")},
    {"id": "304.3.2#r1", "experiment": "showcase-3-ceiling", "run": "304.3.2_runs/main_r1", "pick_model": "anthropic/claude-sonnet-5.5",
     "title": "304.3.2 · T-shaped turning space (ceiling)",
     "headline": "Ceiling: text only 24/24, text + figure 22/24. The text already pins the T.",
     "story": "'Within a 60 in square' with 'arms and base 36 in wide' fixes the T, and the T-turn is widely published. Every model builds the T "
              "polygon itself with construct_shape and searches positions and rotations with place_shape, with or without the figure. "
              "R-2 (cabinets in the corners) and R-5 (corridor branch, needs rotation) are the traps.",
     "key": "construct_shape · vertices: the T of the figure in both conditions",
     "figure": ("p106_f9.png", "fig_304_3_2.png", "Figure 304.3.2 T-Shaped Turning Space")},
]


def ref_verdicts(rule: dict, cache: dict) -> dict:
    key = (rule["doc"], rule["rule"])
    if key not in cache:
        m = Model(ROOT / rule.get("ifc", "samples/ada_pilot.ifc"))
        cache[key] = verdicts(m, RuleGraph.load(ROOT / "rules" / "reference" / f"{rule['doc']}__{rule['rule']}.rule.json"))
    return cache[key]


def runs(folder: Path):
    for f in sorted(folder.glob("*__*__*.json")):
        yield f, json.loads(f.read_text(encoding="utf-8"))


def to_row(key: str, d: dict, ref: dict) -> dict:
    r = d["row"]
    g = d.get("graph") or None
    v = r.get("verdicts")
    v = json.loads(v) if isinstance(v, str) and v else (v or {})
    ps = (g or {}).get("provenance_stats") or {}
    row = {"item": key, "condition": r["condition"], "backend": "openrouter:" + r["model"], "model": r["model"], "repeat": r["repeat"],
           "reference": ref, "ok": bool(r.get("ok")), "verdicts": v, "all_correct": bool(r.get("all_correct")),
           "element_agreement": r.get("elem_acc"), "nodes": r.get("nodes"), "explored": r.get("explored"), "errors": r.get("tool_errors"),
           "figure_share": ps.get("figure_share", 0.0), "provenance": ps.get("counts", {}), "input_tokens": r.get("input_tokens"),
           "output_tokens": r.get("output_tokens"), "seconds": r.get("seconds"), "graph": g,
           # pilot metrics kept for the CSV and for reading
           "trap_correct": r.get("trap_correct"), "key_arg": r.get("key_arg"), "key_ok": r.get("key_ok"),
           "false_compliance": r.get("false_compliance"), "false_violation": r.get("false_violation")}
    if not row["ok"]:
        row["error"] = r.get("error") or "run did not submit a usable rule"
    return row


def main() -> None:
    cache: dict = {}
    for eid, name, parts in EXPERIMENTS:
        rows, items = [], []
        for rk, folder in parts:
            rule = tvf.RULES[rk]
            key = f"{rule['doc']}#{rule['rule']}"
            items.append(key)
            ref = ref_verdicts(rule, cache)
            rows += [to_row(key, d, ref) for _, d in runs(ROOT / "experiments" / folder)]
        models = sorted({r["backend"] for r in rows})
        job = {"id": eid, "name": name, "total": len(rows), "done": len(rows), "finished": True, "current": "", "showcase": True,
               "model": "pilot samples (see each rule)", "config": {"items": items, "conditions": ["text", "text+figure"], "backends": models, "repeats": "6 (302.3: 10)"},
               "rows": rows}
        d = OUT / "experiments" / eid
        d.mkdir(parents=True, exist_ok=True)
        (d / "results.json").write_text(json.dumps(job, ensure_ascii=False, default=str), encoding="utf-8")
        print(eid, len(rows), "runs")

    cases = []
    for c in CASES:
        rule = tvf.RULES[c["id"]]
        item = tvf.load_rule(c["id"])
        src, dst, cap = c["figure"]
        FIGOUT.mkdir(parents=True, exist_ok=True)
        if (SRCFIG / src).exists():
            shutil.copy(SRCFIG / src, FIGOUT / dst)
        stored = {}
        for cond in ("text", "text+figure"):
            want_correct = cond == "text+figure" or c["id"].startswith("304")
            pick = None
            for f, d in runs(ROOT / "experiments" / c["run"]):
                r = d["row"]
                if r["model"] == c["pick_model"] and r["condition"] == cond and d.get("graph") and bool(r.get("all_correct")) == want_correct:
                    pick = (f, d)
                    break
            f, d = pick
            stored[cond] = {"file": f"experiments/{c['run']}/{f.name}", "model": d["row"]["model"], "repeat": d["row"]["repeat"],
                            "all_correct": bool(d["row"]["all_correct"]), "key_arg": d["row"].get("key_arg"),
                            "verdicts": json.loads(d["row"]["verdicts"]) if isinstance(d["row"]["verdicts"], str) else d["row"]["verdicts"], "graph": d["graph"]}
        cases.append({k: v for k, v in c.items() if k not in ("figure", "run", "pick_model")} | {
            "key": f"{rule['doc']}#{rule['rule']}", "sample": Path(rule["ifc"]).name, "clause_title": item["title"], "task_title": item["task_title"],
            "text": f"{item['text']}\n\nCheck only this requirement of the clause: {item['task']}",
            "figure": {"source": "preset", "file": f"ada2010/figures/{dst}", "caption": cap},
            "reference_verdicts": ref_verdicts(rule, cache), "runs": stored})
    (OUT / "cases.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    print("cases:", [c["id"] for c in cases])


if __name__ == "__main__":
    main()
