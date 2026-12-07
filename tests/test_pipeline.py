"""End-to-end checks without a language model: reference rule graphs on the sample model,
plus the agent loop driven by a scripted fake backend."""

from pathlib import Path

import pytest

from figacc.agent import load_clause, run_agent
from figacc.graph import RuleGraph, execute
from figacc.llm import Backend, ToolCall, Turn
from figacc.model import Model

ROOT = Path(__file__).resolve().parent.parent
IFC = ROOT / "samples" / "ada_pilot.ifc"
CLAUSES = ROOT / "regulations" / "ada2010" / "clauses.yaml"


@pytest.fixture(scope="module")
def model():
    if not IFC.exists():
        from samples.make_sample_ifc import build

        build(str(IFC))
    return Model(str(IFC))


def verdict(model, graph):
    trace = execute(model, graph)
    assert not trace.errors, trace.errors
    res = trace.results[graph.outputs[0]]["results"]
    return {model.element(int(i)).Name: r["pass"] for i, r in res.items()}, trace


def door_graph(measured_between):
    g = RuleGraph("ADA-404.2.3", "Doors - Clear Width")
    g.add("select_by_class", {"ifc_class": "IfcDoor"})
    g.add("compute_door_clear_width", {"input": "n1", "measured_between": measured_between})
    g.add("check_values", {"input": "n2", "operator": ">=", "threshold": 815, "requirement": "32 in (815 mm) min"})
    g.outputs = ["n3"]
    return g


def test_door_width_figure_convention_changes_verdict(model):
    v_lining, _ = verdict(model, door_graph("lining_faces"))
    v_fig, _ = verdict(model, door_graph("door_face_and_stop"))
    assert v_lining == {"D-A": False, "D-B": True, "D-C": True}
    assert v_fig == {"D-A": False, "D-B": True, "D-C": False}


def wc_graph():
    g = RuleGraph("ADA-604.2", "Water Closets - Location")
    g.add("select_by_class", {"ifc_class": "IfcSanitaryTerminal"})
    g.add("filter_by_attribute", {"input": "n1", "attribute": "PredefinedType", "operator": "equals", "value": "TOILETPAN"})
    g.add("select_by_class", {"ifc_class": "IfcWall"})
    g.add("compute_wall_distances", {"sources": "n2", "targets": "n3", "report": "side"})
    g.add("check_values", {"input": "n4", "operator": "between", "threshold": 405, "threshold_max": 455, "requirement": "16-18 in (405-455 mm)"})
    g.outputs = ["n5"]
    return g


def test_wc_centerline(model):
    v, trace = verdict(model, wc_graph())
    assert v == {"WC-A": False, "WC-B": True}
    vals = {model.element(int(i)).Name: x for i, x in trace.results["n4"]["values"].items()}
    assert vals == {"WC-A": 550.0, "WC-B": 430.0}


def turning_graph():
    g = RuleGraph("ADA-603.2.1", "Toilet and Bathing Rooms - Turning Space")
    g.add("select_by_class", {"ifc_class": "IfcSpace"})
    g.add("filter_by_attribute", {"input": "n1", "attribute": "Name", "operator": "contains", "value": "toilet"})
    g.add("select_by_class", {"ifc_class": "IfcSanitaryTerminal"})
    g.add("compute_turning_circle", {"spaces": "n2", "obstacles": "n3"})
    g.add("check_values", {"input": "n4", "operator": ">=", "threshold": 1525, "requirement": "60 in (1525 mm) diameter min"})
    g.outputs = ["n5"]
    return g


def test_turning_space(model):
    v, _ = verdict(model, turning_graph())
    assert v == {"Toilet A": False, "Toilet B": True}


def test_rule_roundtrip(tmp_path, model):
    g = wc_graph()
    g.save(tmp_path / "r.json")
    v, _ = verdict(model, RuleGraph.load(tmp_path / "r.json"))
    assert v["WC-A"] is False


class ScriptedBackend(Backend):
    name = "scripted"

    def __init__(self, calls):
        self.calls = calls

    def start(self, system, text, images, tools):
        self.prompt = text

    def step(self):
        name, args = self.calls.pop(0)
        return Turn("", [ToolCall(f"c{len(self.calls)}", name, args)], done=False)

    def add_results(self, results):
        self.last = results


def test_agent_loop_with_scripted_backend(model):
    clause = load_clause(CLAUSES, "ADA-404.2.3")
    script = [
        ("select_by_class", {"ifc_class": "IfcDoor"}),
        ("inspect_elements", {"input": "n1"}),
        ("compute_door_clear_width", {"input": "n1", "measured_between": "door_face_and_stop"}),
        ("check_values", {"input": "n2", "operator": ">=", "threshold": 815, "requirement": "815 mm min"}),
        ("submit_rule", {"outputs": ["n3"], "interpretation": "x", "figure_findings": "y", "limitations": ""}),
    ]
    run = run_agent(model, clause, ScriptedBackend(script), log=lambda *_: None)
    assert [n.tool for n in run.graph.prune().nodes] == ["select_by_class", "compute_door_clear_width", "check_values"]
