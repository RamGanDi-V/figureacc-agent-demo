"""Command line entry points.

  python -m figacc.cli run    --ifc samples/ada_pilot.ifc --clause ADA-404.2.3 [--backend openrouter[:model]]
  python -m figacc.cli replay --ifc other.ifc --rule rules/ADA-404.2.3.json
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from dotenv import load_dotenv

from .agent import load_clause, run_agent
from .graph import RuleGraph, execute
from .model import Model
from .report import clause_payload, write_report

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CLAUSES = ROOT / "regulations" / "ada2010" / "clauses.yaml"


def cmd_run(a):
    from .llm import make_backend

    model = Model(a.ifc)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_dir = Path(a.out) / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    payloads = []
    for cid in a.clause:
        clause = load_clause(a.clauses, cid)
        print(f"\n== {cid}: {clause['title']}  (backend {a.backend}, mode {a.mode}, figures {'off' if a.no_figure else 'on'}, text {a.text})")
        run = run_agent(model, clause, make_backend(a.backend), use_figures=not a.no_figure, inputs=a.inputs, text_key=a.text, max_steps=a.max_steps, mode=a.mode)
        rule = run.graph.prune()
        rule.save(out_dir / f"{cid}.rule.json")
        (out_dir / f"{cid}.transcript.json").write_text(json.dumps({"transcript": run.transcript, "usage": run.usage}, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        payloads.append(clause_payload(clause, run.graph, run.trace, run.limitations, run.transcript, a.text))
        print(f"  rule graph: {len(rule.nodes)} nodes (of {len(run.graph.nodes)} explored), argument sources {rule.provenance_stats()['counts']} -> {out_dir / (cid + '.rule.json')}")
    write_report(out_dir / "report.html", model, payloads)
    print(f"\nreport: {out_dir / 'report.html'}")


def cmd_replay(a):
    """Run saved rule graphs on a model without any language model."""
    model = Model(a.ifc)
    payloads = []
    for rp in a.rule:
        g = RuleGraph.load(rp)
        clause = load_clause(a.clauses, g.clause_id)
        trace = execute(model, g)
        for o in g.outputs:
            r = trace.results.get(o)
            if r:
                fails = [model.element(int(i)).Name for i, v in r["results"].items() if v["pass"] is False]
                print(f"{g.clause_id} {o}: {len(r['results'])} checked, fail: {fails or 'none'}")
            else:
                print(f"{g.clause_id} {o}: ERROR {trace.errors}")
        payloads.append(clause_payload(clause, g, trace, text_key=g.meta.get("text_variant", "text")))
    out = Path(a.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    write_report(out, model, payloads)
    print(f"report: {out}")


def main():
    load_dotenv()
    p = argparse.ArgumentParser(prog="figacc")
    sub = p.add_subparsers(required=True)

    r = sub.add_parser("run", help="Let the MLLM agent interpret clauses and check the model.")
    r.add_argument("--ifc", required=True)
    r.add_argument("--clause", nargs="+", required=True)
    r.add_argument("--clauses", default=str(DEFAULT_CLAUSES))
    r.add_argument("--backend", default="openrouter", help="openrouter[:<model>] (default: OPENROUTER_MODEL or the best-value model) | anthropic[:<model>]")
    r.add_argument("--no-figure", action="store_true", help="Ablation: give the agent the text only.")
    r.add_argument("--inputs", choices=["text+figure", "text", "figure"], default=None, help="Modality ablation (overrides --no-figure).")
    r.add_argument("--text", default="text", help="Clause text variant key in clauses.yaml, e.g. text_without_convention.")
    r.add_argument("--max-steps", type=int, default=25)
    r.add_argument("--mode", default="interactive", choices=["interactive", "oneshot"], help="oneshot = ablation: compose the whole rule blind, run after.")
    r.add_argument("--out", default="runs")
    r.set_defaults(fn=cmd_run)

    q = sub.add_parser("replay", help="Execute saved rule graphs deterministically (no LLM).")
    q.add_argument("--ifc", required=True)
    q.add_argument("--rule", nargs="+", required=True)
    q.add_argument("--clauses", default=str(DEFAULT_CLAUSES))
    q.add_argument("--report", default="runs/replay/report.html")
    q.set_defaults(fn=cmd_replay)

    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
