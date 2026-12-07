"""Experiments: run the agent on many rules under different inputs (text, figure, text+figure,
one-shot) and report what the figure changes.

An item is a rule with a hand-made reference graph, whose verdicts on the IFC model are the
ground truth:
  * pilot clauses (regulations/ada2010/clauses.yaml + rules/reference/<id>.rule.json)
  * the same pilot clauses without their measuring sentence (key suffix ~no-convention), where
    only the figure says how to measure
  * atomic rules (rules/atomic/<doc>__<clause>.json) that have a reference graph saved as
    rules/reference/<doc>__<clause>__<rule>.rule.json (made in the graph editor). The agent gets
    the whole clause (text + all its figures) and is asked to check that one rule; it is scored on
    that rule alone. Rules with a measurement sentence also run without it (~no-convention).
"""

from __future__ import annotations

import json
import re
import time
import traceback
from pathlib import Path

import yaml

from .agent import run_agent
from .atomic import without as _without
from .graph import RuleGraph, execute
from .model import Model

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "rules" / "reference"
ATOMIC = ROOT / "rules" / "atomic"
CLAUSES = ROOT / "regulations" / "ada2010" / "clauses.yaml"

CONDITIONS = {
    "text": {"inputs": "text", "mode": "interactive", "label": "Text only"},
    "figure": {"inputs": "figure", "mode": "interactive", "label": "Figure only"},
    "text+figure": {"inputs": "text+figure", "mode": "interactive", "label": "Text + figure"},
    "oneshot": {"inputs": "text+figure", "mode": "oneshot", "label": "Text + figure, one-shot"},
}


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-")


def reference_path(key: str) -> Path:
    """'ADA-404.2.3' -> ADA-404.2.3.rule.json; 'ADA-Standards__404.2.3#a1' -> ADA-Standards__404.2.3__a1.rule.json"""
    key = key.split("~")[0]  # variants share the reference of their rule
    return REFERENCE / f"{'__'.join(_slug(p) for p in key.split('#'))}.rule.json"


def items(webdata: Path) -> list[dict]:
    out = []
    pilots = yaml.safe_load(CLAUSES.read_text(encoding="utf-8")) if CLAUSES.exists() else {}
    for cid, c in pilots.items():
        ref = reference_path(cid)
        if not ref.exists():
            continue
        figs = [CLAUSES.parent / "figures" / f["file"] for f in c.get("figures", [])]
        out.append({"key": cid, "kind": "pilot clause", "title": c.get("title", ""), "text": c["text"], "figure_paths": [str(p) for p in figs if p.exists()],
                    "figures_missing": sum(1 for p in figs if not p.exists()), "captions": [f["caption"] for f in c.get("figures", [])], "roles": [], "reference": ref.name})
        if c.get("text_without_convention"):  # ablation: only the figure says how to measure
            out.append({**out[-1], "key": f"{cid}~no-convention", "kind": "pilot clause, measuring sentence removed", "text": c["text_without_convention"]})
    for p in sorted(ATOMIC.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        stem = p.stem.split("__")[0]
        docdir = next(iter(sorted((webdata / "docs").glob(f"src-{stem.lower()}-*"))), None) if (webdata / "docs").exists() else None
        fids = d.get("figures_available", [])
        paths = [docdir / "figures" / f"{f}.png" for f in fids] if docdir else []
        caps = {}
        if docdir and (docdir / "index.json").exists():
            caps = {f["id"]: f["caption"] for f in json.loads((docdir / "index.json").read_text(encoding="utf-8"))["figures"]}
        for r in d.get("rules", []):
            key = f"{p.stem}#{r['id']}"
            ref = reference_path(key)
            if not ref.exists():
                continue
            pairs = [f for f in r.get("figures", []) if f.get("role") != "F0"]
            base = {"key": key, "kind": "atomic rule", "title": f"{d.get('clause_title', d.get('clause_id'))}: {r.get('title', '')}",
                    "clause_title": d.get("clause_title", ""), "text": d.get("clause_text", ""), "task": r.get("obligation_quote", ""), "task_title": r.get("title", ""),
                    "figure_paths": [str(x) for x in paths if x.exists()], "figures_missing": len(fids) - sum(1 for x in paths if x.exists()),
                    "captions": [caps.get(f, f) for f in fids], "roles": sorted({f["role"] for f in pairs}), "slots": sorted({f.get("slot", "") for f in pairs}), "status": d.get("status", "draft"), "reference": ref.name}
            out.append(base)
            mq = (r.get("measurement") or {}).get("quote")
            if mq:  # ablation: the measuring sentence removed, only the figure says how to measure
                out.append({**base, "key": f"{key}~no-convention", "kind": "atomic rule, measuring sentence removed", "text": _without(base["text"], mq)})
    return out


def verdicts(model: Model, graph: RuleGraph, trace=None) -> dict:
    trace = trace or execute(model, graph)
    out = {}
    for o in graph.outputs:
        for k, r in (trace.results.get(o) or {}).get("results", {}).items():
            name = model.element(int(k)).Name or k
            out[name] = out.get(name, True) and r["pass"]
    return out


def run_one(model: Model, item: dict, condition: str, backend, ref_verdicts: dict) -> dict:
    cfg = CONDITIONS[condition]
    clause = {"id": item["key"].split("~")[0], "title": item.get("clause_title") or item["title"], "text": item["text"], "task": item.get("task", ""), "task_title": item.get("task_title", ""),
              "figures": [{"caption": c} for c in item["captions"]], "figure_paths": [Path(p) for p in item["figure_paths"]]}
    row = {"item": item["key"], "condition": condition, "reference": ref_verdicts}
    t0 = time.time()
    try:
        run = run_agent(model, clause, backend, log=lambda *_: None, inputs=cfg["inputs"], mode=cfg["mode"])
        rule = run.graph.prune()
        got = verdicts(model, run.graph, run.trace)
        agree = sum(1 for k, v in ref_verdicts.items() if got.get(k) == v)
        st = rule.provenance_stats()
        row.update(ok=True, verdicts=got, all_correct=got == ref_verdicts, element_agreement=round(agree / len(ref_verdicts), 3) if ref_verdicts else None,
                   nodes=len(rule.nodes), explored=len(run.graph.nodes), errors=len(run.trace.errors), figure_share=st["figure_share"], provenance=st["counts"],
                   input_tokens=sum(u.get("input_tokens") or 0 for u in run.usage), output_tokens=sum(u.get("output_tokens") or 0 for u in run.usage), graph=rule.to_json())
    except Exception as e:  # recorded, the experiment goes on
        row.update(ok=False, all_correct=False, error=str(e), trace=traceback.format_exc()[-800:])
    row["seconds"] = round(time.time() - t0, 1)
    return row


# ----------------------------------------------------------------------------- report


def _args(graph: dict | None) -> dict:
    """tool -> {arg: (value, source, evidence)} for the non-node arguments of a graph."""
    from .tools import REGISTRY

    out: dict = {}
    for n in (graph or {}).get("nodes", []):
        t = REGISTRY.get(n["tool"])
        prov = {p["arg"]: p for p in n.get("provenance", [])}
        for k, v in n["args"].items():
            if t and k in t.node_inputs or k == "requirement":
                continue
            out.setdefault(n["tool"], {})[k] = (v, prov.get(k, {}).get("source"), prov.get(k, {}).get("evidence"))
    return out


def arg_diff(text_graph: dict | None, fig_graph: dict | None, ref_graph: dict | None) -> list[dict]:
    a, b, r = _args(text_graph), _args(fig_graph), _args(ref_graph)
    rows = []
    for tool in sorted(set(a) | set(b) | set(r)):
        for k in sorted(set(a.get(tool, {})) | set(b.get(tool, {})) | set(r.get(tool, {}))):
            va, vb, vr = (x.get(tool, {}).get(k, (None, None, None)) for x in (a, b, r))
            if va[0] != vb[0]:
                rows.append({"tool": tool, "arg": k, "text": va[0], "text_source": va[1], "text_figure": vb[0], "text_figure_source": vb[1], "evidence": vb[2], "reference": vr[0],
                             "fixed": vb[0] == vr[0] and va[0] != vr[0]})
    return rows


def report(rows: list[dict], item_info: dict[str, dict], references: dict[str, dict]) -> dict:
    conds = [c for c in CONDITIONS if any(r["condition"] == c for r in rows)]
    backends = sorted({r.get("backend", "") for r in rows})
    acc = lambda rs: round(sum(1 for r in rs if r.get("all_correct")) / len(rs), 3) if rs else None  # noqa: E731
    mean = lambda rs, k: round(sum(r[k] for r in rs if r.get(k) is not None) / max(1, sum(1 for r in rs if r.get(k) is not None)), 3) if rs else None  # noqa: E731
    summary = []
    for be in backends:
        for c in conds:
            rs = [r for r in rows if r["condition"] == c and r.get("backend", "") == be]
            summary.append({"backend": be, "condition": c, "runs": len(rs), "accuracy": acc(rs), "element_agreement": mean(rs, "element_agreement"), "figure_share": mean(rs, "figure_share"),
                            "nodes": mean(rs, "nodes"), "failed_runs": sum(1 for r in rs if not r.get("ok")), "tokens": mean(rs, "input_tokens")})
    matrix = []
    for key in dict.fromkeys(r["item"] for r in rows):
        line = {"item": key, "kind": item_info.get(key, {}).get("kind"), "roles": item_info.get(key, {}).get("roles", []), "cells": {}}
        for be in backends:
            for c in conds:
                rs = [r for r in rows if r["item"] == key and r["condition"] == c and r.get("backend", "") == be]
                if rs:
                    line["cells"][f"{be}|{c}"] = {"correct": sum(1 for r in rs if r.get("all_correct")), "runs": len(rs)}
        matrix.append(line)
    changes = []
    for line in matrix:
        for be in backends:
            t, f = line["cells"].get(f"{be}|text"), line["cells"].get(f"{be}|text+figure")
            if not t or not f:
                continue
            gain = f["correct"] / f["runs"] - t["correct"] / t["runs"]
            if gain == 0:
                continue
            rs = [r for r in rows if r["item"] == line["item"] and r.get("backend", "") == be]
            tg = next((r for r in rs if r["condition"] == "text" and not r.get("all_correct") and r.get("graph")), None) or next((r for r in rs if r["condition"] == "text" and r.get("graph")), None)
            fg = next((r for r in rs if r["condition"] == "text+figure" and r.get("all_correct") and r.get("graph")), None) or next((r for r in rs if r["condition"] == "text+figure" and r.get("graph")), None)
            changes.append({"item": line["item"], "backend": be, "gain": round(gain, 3), "text": t, "text_figure": f, "roles": line["roles"],
                            "diff": arg_diff(tg and tg["graph"], fg and fg["graph"], references.get(line["item"])),
                            "text_chain": [n["tool"] for n in (tg or {}).get("graph", {}).get("nodes", [])], "figure_chain": [n["tool"] for n in (fg or {}).get("graph", {}).get("nodes", [])]})
    by_role: dict[str, list[float]] = {}
    for ch in changes + [{"roles": line["roles"], "gain": 0.0} for line in matrix if not any(c["item"] == line["item"] for c in changes) and any(k.endswith("|text") for k in line["cells"])]:
        for role in ch["roles"] or ["(no role tagged)"]:
            by_role.setdefault(role, []).append(ch["gain"])
    roles = [{"role": k, "rules": len(v), "mean_gain": round(sum(v) / len(v), 3)} for k, v in sorted(by_role.items())]
    return {"conditions": conds, "backends": backends, "summary": summary, "matrix": matrix, "changes": sorted(changes, key=lambda c: -c["gain"]), "roles": roles}
