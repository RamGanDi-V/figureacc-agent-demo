"""Rule graph: the tool composition an agent produced, and a deterministic executor for it.

A saved rule graph is the computable representation of a clause. Executing it needs only
the IFC model, not the language model, so the same graph can check other buildings.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .model import Model
from .tools import REGISTRY, Result, ToolError, run_tool, summarize


@dataclass
class Node:
    id: str
    tool: str
    args: dict
    stage: str
    rationale: str = ""
    inputs: list[str] = field(default_factory=list)
    provenance: list[dict] = field(default_factory=list)  # [{arg, source, evidence}]


@dataclass
class RuleGraph:
    clause_id: str
    clause_title: str
    nodes: list[Node] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)  # check nodes that carry the verdict
    interpretation: str = ""  # agent's reading of text + figure, in prose
    figure_findings: str = ""  # what the agent says it took from the figure
    meta: dict = field(default_factory=dict)

    def add(self, tool: str, args: dict, rationale: str = "", provenance: list[dict] | None = None) -> Node:
        t = REGISTRY[tool]
        prov = list(provenance or args.get("provenance") or [])
        args = {k: v for k, v in args.items() if k != "provenance"}
        node = Node(
            id=f"n{len(self.nodes) + 1}",
            tool=tool,
            args=args,
            stage=t.stage,
            rationale=rationale,
            inputs=[args[k] for k in t.node_inputs if args.get(k)],
            provenance=prov,
        )
        self.nodes.append(node)
        return node

    def provenance_stats(self) -> dict:
        """Share of argument values by source, over the nodes of this graph."""
        counts: dict[str, int] = {}
        for n in self.nodes:
            for p in n.provenance:
                counts[p["source"]] = counts.get(p["source"], 0) + 1
        total = sum(counts.values())
        return {"counts": counts, "total": total, "figure_share": round((counts.get("figure", 0) + counts.get("text+figure", 0)) / total, 3) if total else None}

    def to_json(self) -> dict:
        return {
            "format": "figureacc.rulegraph/v2",
            "provenance_stats": self.provenance_stats(),
            "clause_id": self.clause_id,
            "clause_title": self.clause_title,
            "interpretation": self.interpretation,
            "figure_findings": self.figure_findings,
            "nodes": [asdict(n) for n in self.nodes],
            "outputs": self.outputs,
            "meta": self.meta,
        }

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_json(), indent=2, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "RuleGraph":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        g = cls(d["clause_id"], d["clause_title"], interpretation=d.get("interpretation", ""), figure_findings=d.get("figure_findings", ""), meta=d.get("meta", {}))
        g.nodes = [Node(**{k: v for k, v in n.items() if k in Node.__dataclass_fields__}) for n in d["nodes"]]
        g.outputs = d.get("outputs", [])
        return g

    def prune(self) -> "RuleGraph":
        """Drop failed nodes and nodes the outputs do not depend on (agent exploration)."""
        by_id = {n.id: n for n in self.nodes}
        need, stack = set(), list(self.outputs)
        while stack:
            nid = stack.pop()
            if nid in need or nid not in by_id:
                continue
            need.add(nid)
            stack.extend(by_id[nid].inputs)
        g = RuleGraph(self.clause_id, self.clause_title, interpretation=self.interpretation, figure_findings=self.figure_findings, meta=self.meta)
        g.nodes = [n for n in self.nodes if n.id in need]
        g.outputs = list(self.outputs)
        return g


@dataclass
class Trace:
    """Execution record of each node, for the report."""

    results: dict[str, Result] = field(default_factory=dict)
    summaries: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    timings: dict[str, float] = field(default_factory=dict)


def execute_node(model: Model, node: Node, trace: Trace) -> str:
    t0 = time.perf_counter()
    try:
        res = run_tool(model, trace.results, node.tool, node.args)
    except ToolError as e:
        trace.errors[node.id] = str(e)
        return f"ERROR: {e}"
    finally:
        trace.timings[node.id] = round(time.perf_counter() - t0, 4)
    trace.results[node.id] = res
    trace.summaries[node.id] = summarize(model, res)
    return trace.summaries[node.id]


def execute(model: Model, graph: RuleGraph) -> Trace:
    trace = Trace()
    for node in graph.nodes:
        execute_node(model, node, trace)
    return trace
