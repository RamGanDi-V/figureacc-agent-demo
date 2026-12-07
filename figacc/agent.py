"""MLLM agent: reads a clause (text + figures) and composes atomic tools into a rule graph.

Every tool call the agent makes is executed on the IFC model immediately, so the agent
sees real intermediate results (element counts, measured values) while it plans. The
calls that the final verdict depends on form the rule graph.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import ifcopenshell.util.element as uel
import yaml

from .graph import RuleGraph, Trace, execute_node
from .llm import Backend
from .model import Model
from .tools import REGISTRY

SYSTEM = """You are a building-code compliance engineer. You turn one regulation clause into an \
executable check on an IFC building model by composing atomic tools.

How to work:
1. Read the clause text and its figure(s). Figures often fix what the text leaves open: \
reference faces, measurement directions, which element a dimension starts from, ranges. \
Say explicitly what you take from each figure.
2. Build the check as a chain: select (by IFC class) -> filter (narrow to the elements the \
clause governs) -> compute (measure the quantity the clause limits) -> check (compare with \
the threshold, in mm). Every tool returns a node id (n1, n2, ...); later tools take those ids.
3. Use inspect_elements when you need to see names, types or properties before filtering. \
It is for exploration only and is not part of the rule.
4. Each tool result shows real values from the model. If a result looks wrong (empty set, \
implausible value), fix the chain instead of moving on.
5. Use the metric values given in the clause. Choose tool options that match the figure's \
measurement convention.
6. Finish by calling submit_rule with the check node(s) that carry the verdict, your \
interpretation of the clause, and what you took from the figure(s). Do not stop without \
calling submit_rule."""

INSPECT = {
    "name": "inspect_elements",
    "description": "[inspect] Show class, name, predefined type, container and property sets of up to 15 elements of a node. Exploration only.",
    "input_schema": {
        "type": "object",
        "properties": {"input": {"type": "string"}},
        "required": ["input"],
        "additionalProperties": False,
    },
}

SUBMIT = {
    "name": "submit_rule",
    "description": "Finish: name the check node(s) that carry the verdict and explain the interpretation.",
    "input_schema": {
        "type": "object",
        "properties": {
            "outputs": {"type": "array", "items": {"type": "string"}, "description": "Check node ids, e.g. ['n5']."},
            "interpretation": {"type": "string", "description": "How the clause was operationalised, in 2-5 sentences."},
            "figure_findings": {"type": "string", "description": "What the figure(s) contributed that the text alone did not. 'none' if no figure."},
            "limitations": {"type": "string", "description": "Parts of the clause the tools could not express, if any."},
        },
        "required": ["outputs", "interpretation", "figure_findings", "limitations"],
        "additionalProperties": False,
    },
}


@dataclass
class AgentRun:
    graph: RuleGraph
    trace: Trace
    transcript: list[dict] = field(default_factory=list)
    usage: list[dict] = field(default_factory=list)
    limitations: str = ""
    figures_used: list[str] = field(default_factory=list)


def load_clause(clauses_file: str | Path, clause_id: str) -> dict:
    data = yaml.safe_load(Path(clauses_file).read_text(encoding="utf-8"))
    if clause_id not in data:
        raise KeyError(f"{clause_id} not in {clauses_file}. Available: {', '.join(data)}")
    c = data[clause_id]
    c["id"] = clause_id
    c["figure_paths"] = [Path(clauses_file).parent / "figures" / f["file"] for f in c.get("figures", [])]
    return c


def _inspect(model: Model, trace: Trace, node_id: str) -> str:
    r = trace.results.get(node_id)
    if not r or r["kind"] != "elements":
        return f"ERROR: {node_id} is not an element node."
    rows = []
    for i in r["ids"][:15]:
        el = model.element(i)
        cont = uel.get_container(el) or uel.get_aggregate(el)
        psets = {k: {pk: pv for pk, pv in v.items() if pk != "id"} for k, v in uel.get_psets(el).items()}
        rows.append(
            {**model.describe(i), "container": getattr(cont, "Name", None), "long_name": getattr(el, "LongName", None), "psets": psets}
        )
    return json.dumps(rows, ensure_ascii=False, default=str)


def run_agent(
    model: Model,
    clause: dict,
    backend: Backend,
    use_figures: bool = True,
    text_key: str = "text",
    max_steps: int = 25,
    log=print,
    on_event=None,
) -> AgentRun:
    emit = on_event or (lambda e: None)
    figures = [p for p in clause["figure_paths"] if p.exists()] if use_figures else []
    missing = [p.name for p in clause["figure_paths"] if not p.exists()]
    if use_figures and missing:
        log(f"  ! figure file(s) missing, running without them: {', '.join(missing)}")

    captions = "\n".join(f"- {f['caption']}" for f, p in zip(clause.get("figures", []), clause["figure_paths"]) if p in figures)
    prompt = (
        f"Clause {clause['id']} - {clause['title']}\n\n{clause[text_key].strip()}\n\n"
        + (f"Attached figure(s):\n{captions}\n\n" if figures else "No figure is attached.\n\n")
        + f"Scope hint: {clause.get('scope_hint', '-')}\n\n"
        + "IFC model inventory (class: count, examples, predefined types):\n"
        + json.dumps(model.summary(), ensure_ascii=False, indent=1)
    )

    tools = [t.schema() for t in REGISTRY.values()] + [INSPECT, SUBMIT]
    backend.start(SYSTEM, prompt, figures, tools)

    graph = RuleGraph(clause["id"], clause["title"])
    graph.meta = {"backend": backend.name, "model": getattr(backend, "model", None), "figures": [p.name for p in figures], "text_variant": text_key}
    trace = Trace()
    run = AgentRun(graph, trace, figures_used=[p.name for p in figures])
    run.transcript.append({"role": "user", "text": prompt, "figures": [p.name for p in figures]})

    for step in range(max_steps):
        turn = backend.step()
        run.usage.append(turn.usage)
        if turn.text:
            run.transcript.append({"role": "assistant", "text": turn.text})
            log(f"  agent: {turn.text.strip()[:300]}")
            emit({"type": "text", "text": turn.text})
        if turn.done:
            raise RuntimeError("Agent stopped without calling submit_rule.")

        results, submitted = [], False
        for call in turn.calls:
            if call.name == "submit_rule":
                graph.outputs = list(call.args.get("outputs", []))
                graph.interpretation = call.args.get("interpretation", "")
                graph.figure_findings = call.args.get("figure_findings", "")
                run.limitations = call.args.get("limitations", "")
                bad = [o for o in graph.outputs if o not in trace.results or trace.results[o]["kind"] != "checks"]
                if bad:
                    results.append((call.id, f"ERROR: {bad} are not successful check nodes.", True))
                else:
                    submitted = True
                    results.append((call.id, "Rule submitted.", False))
                    emit({"type": "submit", "args": call.args})
                run.transcript.append({"role": "tool", "name": call.name, "args": call.args})
                continue
            if call.name == "inspect_elements":
                out = _inspect(model, trace, call.args.get("input", ""))
                results.append((call.id, out, out.startswith("ERROR")))
                run.transcript.append({"role": "tool", "name": call.name, "args": call.args, "result": out[:2000]})
                emit({"type": "inspect", "args": call.args, "result": out[:2000]})
                continue
            if call.name not in REGISTRY:
                results.append((call.id, f"ERROR: unknown tool {call.name}", True))
                continue
            rationale = turn.text.strip().splitlines()[-1] if turn.text.strip() else ""
            node = graph.add(call.name, call.args, rationale=rationale)
            out = execute_node(model, node, trace)
            log(f"  {node.id} {call.name}({json.dumps(call.args)}) -> {out[:200]}")
            run.transcript.append({"role": "tool", "node": node.id, "name": call.name, "args": call.args, "result": out})
            emit({"type": "node", "node": asdict(node), "summary": out, "result": trace.results.get(node.id), "error": trace.errors.get(node.id)})
            results.append((call.id, f"{node.id}: {out}", out.startswith("ERROR")))
        backend.add_results(results)
        if submitted:
            return run
    raise RuntimeError(f"Agent did not submit a rule within {max_steps} steps.")
