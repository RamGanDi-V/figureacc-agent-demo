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
executable check on an IFC building model by composing general atomic tools.

The tools are organised in seven stages: select (build the element set) -> filter (narrow it) -> \
relate (pair elements, e.g. a fixture with the wall beside it) -> measure (raw measurements with an \
explicit datum) -> construct (virtual regions such as turning spaces or clear floor spaces) -> \
aggregate (min/max/count) -> check (compare with the requirement). Not every rule needs every stage. \
Each tool returns a node id (n1, n2, ...) that later tools take as input.

How to work:
1. Read the clause text and its figure(s). Figures often fix what the text leaves open: \
measuring datums (which faces or lines a dimension runs between), the shape, size and position of \
a required space, which side of an element, ranges. Read dimension lines carefully.
2. For every argument you set, give its provenance: 'figure' if you read it from the figure, \
'text' if the clause text states it, 'text+figure' if both, 'model_data' if chosen from the IFC \
inventory or earlier results, 'default' if neither says. Quote the evidence briefly. Be honest: \
do not label something 'figure' unless the figure shows it.
3. Use the metric values given in the clause.
__MODE__
Finish by calling submit_rule with the check node(s) that carry the verdict, your interpretation \
of the clause, what you took from the figure(s), and any limitations."""

MODE_INTERACTIVE = """4. Each tool call is executed on the model at once and you see the result (element counts, \
measured values). If a result looks wrong (empty set, implausible value), fix the chain before \
moving on. Use inspect_elements to look at names, types or properties when you need to; it is for \
exploration and is not part of the rule."""

MODE_ONESHOT = """4. Plan the whole chain in advance. Your tool calls are recorded as a plan and are NOT \
executed until you submit; you will not see any results. Call the tools in order, then submit."""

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
    mode: str = "interactive",
    inputs: str | None = None,
) -> AgentRun:
    """mode: 'interactive' = tools run as they are called and the agent sees results (composition
    during execution); 'oneshot' = the agent plans the whole composition blind and it runs after
    submission (the ablation for one-shot function composition)."""
    # inputs: which modality of the clause the agent gets: 'text+figure', 'text' or 'figure'
    inputs = inputs or ("text+figure" if use_figures else "text")
    if inputs not in ("text+figure", "text", "figure"):
        raise ValueError("inputs must be 'text+figure', 'text' or 'figure'")
    use_figures = inputs != "text"
    if mode not in ("interactive", "oneshot"):
        raise ValueError("mode must be 'interactive' or 'oneshot'")
    emit = on_event or (lambda e: None)
    oneshot = mode == "oneshot"
    figures = [p for p in clause["figure_paths"] if p.exists()] if use_figures else []
    missing = [p.name for p in clause["figure_paths"] if not p.exists()]
    if use_figures and missing:
        log(f"  ! figure file(s) missing, running without them: {', '.join(missing)}")

    captions = "\n".join(f"- {f['caption']}" for f, p in zip(clause.get("figures", []), clause["figure_paths"]) if p in figures)
    if inputs == "figure":
        if not figures:
            raise RuntimeError("Figure-only condition needs at least one figure.")
        body = (
            "(The clause text is withheld in this condition. Derive the rule only from the attached "
            "figure(s): read the dimensions, datums, regions and relations they show. Use provenance "
            "source 'figure' for values you read from them.)"
        )
    else:
        body = clause[text_key].strip()
    task = ""
    if clause.get("task"):  # one atomic rule of the clause; the rest gives definitions, conditions, exceptions
        task = (
            "\n\nCheck only this requirement of the clause (use the rest of the clause and the figures for how to "
            "measure it, where it applies and its exceptions):\n"
            + (f"\"{clause.get('task_title') or 'one requirement'}\"" if inputs == "figure" else clause["task"].strip())
        )
    prompt = (
        f"Clause {clause['id']} - {clause['title']}\n\n{body}{task}\n\n"
        + (f"Attached figure(s):\n{captions}\n\n" if figures else "No figure is attached.\n\n")
        + f"Scope hint: {clause.get('scope_hint', '-')}\n\n"
        + "IFC model inventory (class: count, examples, predefined types):\n"
        + json.dumps(model.summary(), ensure_ascii=False, indent=1)
    )

    tools = [t.schema() for t in REGISTRY.values()] + ([] if oneshot else [INSPECT]) + [SUBMIT]
    backend.start(SYSTEM.replace("__MODE__", MODE_ONESHOT if oneshot else MODE_INTERACTIVE), prompt, figures, tools)

    graph = RuleGraph(clause["id"], clause["title"])
    graph.meta = {"backend": backend.name, "model": getattr(backend, "model", None), "figures": [p.name for p in figures], "text_variant": text_key, "mode": mode, "inputs": inputs}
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
                by_id = {n.id: n for n in graph.nodes}
                if oneshot:
                    bad = [o for o in graph.outputs if o not in by_id or by_id[o].stage != "check"]
                else:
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
            if oneshot:
                out = f"queued as {node.id} (not executed)"
                run.transcript.append({"role": "tool", "node": node.id, "name": call.name, "args": call.args, "result": out})
                emit({"type": "planned", "node": asdict(node)})
                results.append((call.id, out, False))
                continue
            out = execute_node(model, node, trace)
            log(f"  {node.id} {call.name}({json.dumps(call.args)}) -> {out[:200]}")
            run.transcript.append({"role": "tool", "node": node.id, "name": call.name, "args": call.args, "result": out})
            emit({"type": "node", "node": asdict(node), "summary": out, "result": trace.results.get(node.id), "error": trace.errors.get(node.id)})
            results.append((call.id, f"{node.id}: {out}", out.startswith("ERROR")))
        backend.add_results(results)
        if submitted:
            if oneshot:  # run the blind plan now
                for node in graph.nodes:
                    out = execute_node(model, node, trace)
                    log(f"  {node.id} {node.tool} -> {out[:200]}")
                    emit({"type": "node", "node": asdict(node), "summary": out, "result": trace.results.get(node.id), "error": trace.errors.get(node.id)})
            return run
    raise RuntimeError(f"Agent did not submit a rule within {max_steps} steps.")
