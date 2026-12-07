"""Tool usage statistics over recorded rule graphs (web runs, ablation runs, reference rules).

A record is one composed graph: {"source", "clause", "model", "inputs", "mode", "ok",
"graph": RuleGraph.to_json(), "kept": [node ids in the final rule], "errors": {node id: msg}}.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from .tools import REGISTRY

# arguments whose values are worth counting (choices the agent makes, not node references)
_SKIP_ARGS = {"input", "sources", "targets", "spaces", "obstacles", "containers", "target", "pairs", "regions", "anchors", "requirement", "provenance"}


def _record_from_graph(g: dict, source: str, kept=None, errors=None, **extra) -> dict:
    meta = g.get("meta") or {}
    return {
        "source": source,
        "clause": g.get("clause_id", ""),
        "model": extra.pop("model", None) or meta.get("model") or meta.get("backend") or source,
        "inputs": meta.get("inputs") or ("text" if meta.get("figures") == [] else "text+figure"),
        "mode": meta.get("mode", "interactive"),
        "ok": extra.pop("ok", True),
        "graph": g,
        "kept": kept if kept is not None else [n["id"] for n in g.get("nodes", [])],
        "errors": errors or {},
        **extra,
    }


def load_records(web_runs: Path | None = None, reference: Path | None = None, ablation_root: Path | None = None) -> list[dict]:
    recs = []
    if web_runs and web_runs.exists():
        for f in sorted(web_runs.glob("*/run.json")):
            try:
                recs.append(json.loads(f.read_text(encoding="utf-8")))
            except Exception:
                continue
    if reference and reference.exists():
        for f in sorted(reference.glob("*.rule.json")):
            recs.append(_record_from_graph(json.loads(f.read_text(encoding="utf-8")), "reference", model="reference (hand-written)"))
    if ablation_root and ablation_root.exists():
        for f in sorted(ablation_root.glob("ablation-*/*.rule.json")):
            g = json.loads(f.read_text(encoding="utf-8"))
            recs.append(_record_from_graph(g, "ablation"))  # saved pruned: every node is kept
    return recs


def tool_stats(records: list[dict]) -> dict:
    per = {name: {"tool": name, "stage": t.stage, "calls": 0, "kept": 0, "errors": 0, "runs": 0, "provenance": Counter(), "args": defaultdict(Counter), "models": Counter()} for name, t in REGISTRY.items()}
    chains, stage_counts, lengths = Counter(), Counter(), []
    models, ok = Counter(), 0
    for r in records:
        g = r["graph"]
        kept = set(r.get("kept") or [])
        models[r.get("model") or "?"] += 1
        ok += bool(r.get("ok", True))
        used = set()
        for n in g.get("nodes", []):
            s = per.get(n["tool"])
            if s is None:  # tool renamed or removed since the run
                s = per[n["tool"]] = {"tool": n["tool"], "stage": n.get("stage", "?"), "calls": 0, "kept": 0, "errors": 0, "runs": 0, "provenance": Counter(), "args": defaultdict(Counter), "models": Counter()}
            s["calls"] += 1
            s["kept"] += n["id"] in kept
            s["errors"] += n["id"] in (r.get("errors") or {})
            s["models"][r.get("model") or "?"] += 1
            used.add(n["tool"])
            for p in n.get("provenance") or []:
                s["provenance"][p.get("source", "?")] += 1
            for k, v in (n.get("args") or {}).items():
                if k not in _SKIP_ARGS and isinstance(v, (str, int, float, bool)):
                    s["args"][k][str(v)] += 1
        for t in used:
            per[t]["runs"] += 1
        rule = [n for n in g.get("nodes", []) if n["id"] in kept]
        if rule:
            lengths.append(len(rule))
            chains[" → ".join(n["tool"] for n in rule)] += 1
            for n in rule:
                stage_counts[n.get("stage", "?")] += 1
    tools = []
    for s in per.values():
        tools.append({
            **{k: s[k] for k in ("tool", "stage", "calls", "kept", "errors", "runs")},
            "kept_rate": round(s["kept"] / s["calls"], 3) if s["calls"] else None,
            "error_rate": round(s["errors"] / s["calls"], 3) if s["calls"] else None,
            "provenance": dict(s["provenance"]),
            "args": {k: dict(c.most_common(6)) for k, c in s["args"].items()},
            "models": dict(s["models"]),
        })
    tools.sort(key=lambda t: (-t["calls"], t["tool"]))
    return {
        "records": len(records),
        "ok": ok,
        "models": dict(models),
        "unused": [t["tool"] for t in tools if t["calls"] == 0],
        "stage_counts": dict(stage_counts),
        "mean_rule_length": round(sum(lengths) / len(lengths), 2) if lengths else None,
        "top_chains": [{"chain": c, "count": n} for c, n in chains.most_common(8)],
        "tools": tools,
    }
