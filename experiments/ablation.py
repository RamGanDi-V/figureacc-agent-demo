"""Ablation runner for the paper.

Runs every (clause x condition x backend) combination on one IFC model, compares the
verdicts with the hand-written reference graphs, and writes one CSV row per run.

Conditions
  full            text + figure, interactive composition (the proposed method)
  text_only       text, no figure
  figure_only     figure, no text (only clause id and title)
  no_convention   text without the measuring convention (if the clause has that variant) + figure
  no_convention_text_only   same text, no figure (the figure is then the only source)
  oneshot         text + figure, the whole composition planned blind, run after (vs Zheng et al. 2026)

    python experiments/ablation.py --ifc samples/ada_pilot.ifc --backend anthropic:claude-opus-5-5 --repeats 3

Each run costs API tokens; start with --repeats 1 and one backend.
"""

import argparse
import csv
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from figacc.agent import load_clause, run_agent  # noqa: E402
from figacc.graph import RuleGraph, execute  # noqa: E402
from figacc.llm import make_backend  # noqa: E402
from figacc.model import Model  # noqa: E402

CLAUSES = ROOT / "regulations" / "ada2010" / "clauses.yaml"
CONDITIONS = {
    "full": dict(use_figures=True, text_key="text", mode="interactive"),
    "text_only": dict(use_figures=False, text_key="text", mode="interactive"),
    "figure_only": dict(inputs="figure", text_key="text", mode="interactive"),
    "no_convention": dict(use_figures=True, text_key="text_without_convention", mode="interactive"),
    "no_convention_text_only": dict(use_figures=False, text_key="text_without_convention", mode="interactive"),
    "oneshot": dict(use_figures=True, text_key="text", mode="oneshot"),
}


def verdicts(model, graph, trace=None):
    trace = trace or execute(model, graph)
    out = {}
    for o in graph.outputs:
        for k, r in (trace.results.get(o) or {}).get("results", {}).items():
            name = model.element(int(k)).Name
            out[name] = out.get(name, True) and r["pass"]
    return out


def main():
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("--ifc", default=str(ROOT / "samples" / "ada_pilot.ifc"))
    ap.add_argument("--clause", nargs="*", default=["ADA-404.2.3", "ADA-404.2.4.1", "ADA-604.2", "ADA-603.2.1"])
    ap.add_argument("--condition", nargs="*", default=list(CONDITIONS))
    ap.add_argument("--backend", nargs="*", default=["anthropic:claude-opus-5-5"])
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--out", default=str(ROOT / "runs" / f"ablation-{time.strftime('%Y%m%d-%H%M%S')}"))
    a = ap.parse_args()

    model = Model(a.ifc)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for cid in a.clause:
        clause = load_clause(CLAUSES, cid)
        ref = verdicts(model, RuleGraph.load(ROOT / "rules" / "reference" / f"{cid}.rule.json"))
        for cond in a.condition:
            cfg = CONDITIONS[cond]
            if cfg["text_key"] not in clause:
                continue
            for be in a.backend:
                for rep in range(a.repeats):
                    tag = f"{cid}__{cond}__{be.replace('/', '_').replace(':', '_')}__{rep}"
                    row = {"clause": cid, "condition": cond, "backend": be, "repeat": rep, "reference": json.dumps(ref)}
                    t0 = time.time()
                    try:
                        run = run_agent(model, clause, make_backend(be), log=lambda *_: None, **cfg)
                        rule = run.graph.prune()
                        rule.save(out / f"{tag}.rule.json")
                        got = verdicts(model, run.graph, run.trace)
                        agree = sum(1 for k, v in ref.items() if got.get(k) == v)
                        st = rule.provenance_stats()
                        row.update(
                            verdicts=json.dumps(got),
                            element_agreement=round(agree / len(ref), 3) if ref else None,
                            all_correct=got == ref,
                            nodes=len(rule.nodes),
                            explored=len(run.graph.nodes),
                            errors=len(run.trace.errors),
                            figure_share=st["figure_share"],
                            provenance=json.dumps(st["counts"]),
                            input_tokens=sum(u.get("input_tokens") or 0 for u in run.usage),
                            output_tokens=sum(u.get("output_tokens") or 0 for u in run.usage),
                        )
                    except Exception as e:
                        row.update(error=str(e), trace=traceback.format_exc()[-500:])
                    row["seconds"] = round(time.time() - t0, 1)
                    rows.append(row)
                    print(tag, {k: row.get(k) for k in ("all_correct", "element_agreement", "figure_share", "error")})
                    with open(out / "results.csv", "w", newline="", encoding="utf-8") as fh:
                        keys = sorted({k for r in rows for k in r})
                        w = csv.DictWriter(fh, fieldnames=keys)
                        w.writeheader()
                        w.writerows(rows)
    print("results:", out / "results.csv")


if __name__ == "__main__":
    main()
