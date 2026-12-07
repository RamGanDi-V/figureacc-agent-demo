"""End-to-end checks without a language model: reference rule graphs on the sample model,
plus the agent loop driven by a scripted fake backend."""

from pathlib import Path

import pytest

from figacc.agent import load_clause, run_agent
from figacc.graph import RuleGraph, execute
from figacc.llm import Backend, ToolCall, Turn
from figacc.model import Model
from rules import build_reference as ref

ROOT = Path(__file__).resolve().parent.parent
IFC = ROOT / "samples" / "ada_pilot.ifc"
CLAUSES = ROOT / "regulations" / "ada2010" / "clauses.yaml"


@pytest.fixture(scope="module")
def model():
    if not IFC.exists():
        from samples.make_sample_ifc import build

        build(str(IFC))
    return Model(str(IFC))


def verdict(model, graph, out=0):
    trace = execute(model, graph)
    assert not trace.errors, trace.errors
    res = trace.results[graph.outputs[out]]["results"]
    return {model.element(int(i)).Name: r["pass"] for i, r in res.items()}, trace


def test_door_width_figure_datum_changes_verdict(model):
    v_lining, _ = verdict(model, ref.door_clear_width("between_linings"))
    v_fig, _ = verdict(model, ref.door_clear_width("door_face_to_stop"))
    assert v_lining == {"D-A": False, "D-B": True, "D-C": True}
    assert v_fig == {"D-A": False, "D-B": True, "D-C": False}


def test_wc_centerline(model):
    v, trace = verdict(model, ref.wc_location())
    assert v == {"WC-A": False, "WC-B": True}
    vals = {model.element(int(i)).Name: x for i, x in trace.results["n5"]["values"].items()}
    assert vals == {"WC-A": 550.0, "WC-B": 430.0}


def test_turning_space(model):
    v, trace = verdict(model, ref.turning_space())
    assert v == {"Toilet A": False, "Toilet B": True}


def test_maneuvering_clearance(model):
    walls, _ = verdict(model, ref.maneuvering_clearance(), 0)
    fixtures, _ = verdict(model, ref.maneuvering_clearance(), 1)
    assert all(walls.values())
    assert fixtures == {"D-A": False, "D-B": True, "D-C": True}


def test_rule_roundtrip_keeps_provenance(tmp_path, model):
    g = ref.wc_location()
    g.save(tmp_path / "r.json")
    g2 = RuleGraph.load(tmp_path / "r.json")
    assert g2.nodes[3].provenance[0]["source"] == "text+figure"
    v, _ = verdict(model, g2)
    assert v["WC-A"] is False


def test_tools_are_rule_agnostic():
    from figacc.tools import REGISTRY, STAGES

    assert {t.stage for t in REGISTRY.values()} == set(STAGES)
    assert not any(n.startswith("compute_") for n in REGISTRY)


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
        ("measure_width", {"input": "n1", "datum": "door_face_to_stop", "provenance": [{"arg": "datum", "source": "figure", "evidence": "Fig. 404.2.3"}]}),
        ("check_values", {"input": "n2", "operator": ">=", "threshold": 815, "requirement": "815 mm min"}),
        ("submit_rule", {"outputs": ["n3"], "interpretation": "x", "figure_findings": "y", "limitations": ""}),
    ]
    run = run_agent(model, clause, ScriptedBackend(script), log=lambda *_: None)
    pruned = run.graph.prune()
    assert [n.tool for n in pruned.nodes] == ["select_by_class", "measure_width", "check_values"]
    assert pruned.nodes[1].provenance[0]["source"] == "figure" and "provenance" not in pruned.nodes[1].args


def test_oneshot_mode_runs_plan_after_submit(model):
    clause = load_clause(CLAUSES, "ADA-404.2.3")
    script = [
        ("select_by_class", {"ifc_class": "IfcDoor"}),
        ("measure_width", {"input": "n1", "datum": "between_linings"}),
        ("check_values", {"input": "n2", "operator": ">=", "threshold": 815, "requirement": "815 mm min"}),
        ("submit_rule", {"outputs": ["n3"], "interpretation": "x", "figure_findings": "y", "limitations": ""}),
    ]
    be = ScriptedBackend(script)
    seen = []
    run = run_agent(model, clause, be, mode="oneshot", log=lambda *_: None, on_event=seen.append)
    assert [e["type"] for e in seen][:3] == ["planned"] * 3
    assert run.trace.results["n3"]["kind"] == "checks"


def test_figure_only_withholds_text(model, tmp_path):
    clause = load_clause(CLAUSES, "ADA-404.2.3")
    img = tmp_path / "f.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")
    clause["figure_paths"] = [img]
    be = ScriptedBackend([("select_by_class", {"ifc_class": "IfcDoor"}), ("submit_rule", {"outputs": ["n1"], "interpretation": "", "figure_findings": "", "limitations": ""})])
    try:
        run_agent(model, clause, be, inputs="figure", log=lambda *_: None)
    except Exception:
        pass  # n1 is not a check node; only the prompt matters here
    assert "withheld" in be.prompt and "32 inches" not in be.prompt


def test_deep_doorway_tools(model):
    """404.2.3 r2: only doorways deeper than 610 mm need 915 mm; D-B sits in a 650 mm deep reveal."""
    from figacc.tools import run_tool

    r = {}
    r["n1"] = run_tool(model, r, "select_by_class", {"ifc_class": "IfcDoor"})
    r["n2"] = run_tool(model, r, "measure_depth", {"input": "n1", "datum": "opening_depth"})
    depth = {model.element(int(k)).Name: v for k, v in r["n2"]["values"].items()}
    assert depth == {"D-A": 100.0, "D-B": 650.0, "D-C": 100.0}
    r["n3"] = run_tool(model, r, "filter_by_value", {"input": "n2", "operator": ">", "threshold": 610})
    assert [model.element(i).Name for i in r["n3"]["ids"]] == ["D-B"]
    lining = run_tool(model, r, "measure_depth", {"input": "n1", "datum": "lining_depth"})
    assert sorted(lining["values"].values()) == [100.0, 100.0, 650.0]


def test_projection_tools(model):
    """404.2.3 r3/r4/e2: projections into the clear opening by height band, with the door-closer exception."""
    from figacc.tools import run_tool

    name = lambda vals: {model.element(int(k)).Name: v for k, v in vals.items()}  # noqa: E731
    r = {}
    r["d"] = run_tool(model, r, "select_by_class", {"ifc_class": "IfcDoor"})
    r["o"] = run_tool(model, r, "select_by_class", {"ifc_class": "IfcBuildingElementProxy"})
    r["low"] = run_tool(model, r, "construct_clear_opening", {"doors": "d", "datum": "door_face_to_stop", "z_min_mm": 0, "z_max_mm": 865})
    assert name(run_tool(model, r, "measure_projection", {"regions": "low", "obstacles": "o"})["values"]) == {"D-A": 0.0, "D-B": 80.0, "D-C": 0.0}
    r["mid"] = run_tool(model, r, "construct_clear_opening", {"doors": "d", "datum": "door_face_to_stop", "z_min_mm": 865, "z_max_mm": 2030})
    assert name(run_tool(model, r, "measure_projection", {"regions": "mid", "obstacles": "o"})["values"]) == {"D-A": 120.0, "D-B": 80.0, "D-C": 130.0}
    r["closer"] = run_tool(model, r, "filter_by_attribute", {"input": "o", "attribute": "ObjectType", "operator": "equals", "value": "DOOR_CLOSER"})
    r["rest"] = run_tool(model, r, "combine_sets", {"a": "o", "b": "closer", "op": "difference"})
    assert name(run_tool(model, r, "measure_projection", {"regions": "mid", "obstacles": "rest"})["values"])["D-A"] == 0.0


def test_new_references_verdicts(model):
    from figacc.experiment import verdicts

    ref = ROOT / "rules" / "reference"
    assert verdicts(model, RuleGraph.load(ref / "ADA-Standards__404.2.3__r2.rule.json")) == {"D-B": False}
    assert verdicts(model, RuleGraph.load(ref / "ADA-Standards__404.2.3__r3.rule.json")) == {"D-A": True, "D-B": False, "D-C": True}
    assert verdicts(model, RuleGraph.load(ref / "ADA-Standards__404.2.3__r4.rule.json")) == {"D-A": True, "D-B": True, "D-C": False}


def test_carpet_pile_height_datum(model):
    """302.2 r4: pile height counts only the pile layer (Figure/Advisory datum); CP-2 is the datum trap."""
    from figacc import tools
    from figacc.experiment import verdicts

    ref = Path(__file__).resolve().parents[1] / "rules" / "reference"
    g = RuleGraph.load(ref / "ADA-Standards__302.2__r4.rule.json")
    assert verdicts(model, g) == {"CP-1": True, "CP-2": True, "CT-3": True, "CP-4": False}
    # the same graph with the whole build-up counted (no figure / advisory) flips CP-2
    R = {}
    R["c"] = tools.run_tool(model, R, "select_by_class", {"ifc_class": "IfcCovering"})
    R["k"] = tools.run_tool(model, R, "filter_by_material", {"input": "c", "operator": "contains", "value": "carpet"})
    assert {model.element(i).Name for i in R["k"]["ids"]} == {"CP-1", "CP-2", "CT-3", "CP-4"}  # vinyl VF-5 dropped
    total = tools.run_tool(model, R, "measure_layer_thickness", {"input": "k", "layers": ".*"})
    assert {model.element(int(i)).Name: v for i, v in total["values"].items()}["CP-2"] == 16.0
    assert total["details"][R["k"]["ids"][0]]["layers"][0]["counted"] is True
