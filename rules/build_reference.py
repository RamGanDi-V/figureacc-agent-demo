"""Hand-written reference rule graphs (expert baseline) for the ADA pilot clauses.

    python rules/build_reference.py      # writes rules/reference/*.rule.json

Each argument carries its provenance, as the agent's graphs do, so agent and expert can be
compared argument by argument.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from figacc.graph import RuleGraph  # noqa: E402


def P(*items):
    return [{"arg": a, "source": s, "evidence": e} for a, s, e in items]


def door_clear_width(datum="door_face_to_stop"):
    g = RuleGraph("ADA-404.2.3", "Doors - Clear Width")
    g.add("select_by_class", {"ifc_class": "IfcDoor"}, provenance=P(("ifc_class", "text", "'Door openings'")))
    g.add("measure_width", {"input": "n1", "datum": datum}, provenance=P(("datum", "text+figure", "'measured between the face of the door and the stop, with the door open 90 degrees'; Fig. 404.2.3 dimension line")))
    g.add("check_values", {"input": "n2", "operator": ">=", "threshold": 815, "requirement": "32 in (815 mm) min"}, provenance=P(("threshold", "text", "'32 inches (815 mm) minimum'")))
    g.outputs = ["n3"]
    return g


def wc_location():
    g = RuleGraph("ADA-604.2", "Water Closets - Location")
    g.add("select_by_class", {"ifc_class": "IfcSanitaryTerminal"}, provenance=P(("ifc_class", "model_data", "water closets are IfcSanitaryTerminal in the model")))
    g.add("filter_by_attribute", {"input": "n1", "attribute": "PredefinedType", "operator": "equals", "value": "TOILETPAN"}, provenance=P(("value", "model_data", "TOILETPAN = water closet")))
    g.add("select_by_class", {"ifc_class": "IfcWall"}, provenance=P(("ifc_class", "text", "'side wall or partition'")))
    g.add("relate_nearest", {"sources": "n2", "targets": "n3", "direction": "side"}, provenance=P(("direction", "text+figure", "'a wall or partition to the rear and to one side'; Fig. 604.2 shows the side wall")))
    g.add("measure_distance", {"pairs": "n4", "from_datum": "centerline"}, provenance=P(("from_datum", "text+figure", "'The centerline of the water closet'; Fig. 604.2 dimension from centerline to wall")))
    g.add("check_values", {"input": "n5", "operator": "between", "threshold": 405, "threshold_max": 455, "requirement": "16-18 in (405-455 mm)"}, provenance=P(("threshold", "text", "'16 inches (405 mm) minimum'"), ("threshold_max", "text", "'18 inches (455 mm) maximum'")))
    g.outputs = ["n6"]
    return g


def turning_space():
    g = RuleGraph("ADA-603.2.1", "Toilet and Bathing Rooms - Turning Space")
    g.add("select_by_class", {"ifc_class": "IfcSpace"}, provenance=P(("ifc_class", "text", "'within the room'")))
    g.add("filter_by_attribute", {"input": "n1", "attribute": "Name", "operator": "contains", "value": "toilet"}, provenance=P(("value", "model_data", "toilet rooms are named 'Toilet ...'")))
    g.add("select_by_class", {"ifc_class": "IfcSanitaryTerminal"}, provenance=P(("ifc_class", "default", "fixtures obstruct the floor")))
    g.add("construct_free_area", {"spaces": "n2", "obstacles": "n3"}, provenance=P(("ignore_obstacles_above_mm", "default", "no knee/toe clearance modelled (306 not applied)")))
    g.add("construct_turning_space", {"regions": "n4", "shape": "circle", "diameter_mm": 1525}, provenance=P(("shape", "text+figure", "'304.3.1 Circular Space'; Fig. 304.3"), ("diameter_mm", "text", "'60 inches (1525 mm) diameter minimum'")))
    g.add("check_exists", {"input": "n5", "requirement": "turning circle 1525 mm fits in the room"}, provenance=P(("requirement", "text", "'shall be provided within the room'")))
    g.outputs = ["n6"]
    return g


def maneuvering_clearance():
    g = RuleGraph("ADA-404.2.4.1", "Doors - Maneuvering Clearances (front approach, pull side)")
    g.add("select_by_class", {"ifc_class": "IfcDoor"}, provenance=P(("ifc_class", "text", "'Swinging doors'")))
    g.add("construct_clear_space", {"anchors": "n1", "side": "swing", "depth_mm": 1525, "beyond_latch_mm": 455}, provenance=P(
        ("side", "text+figure", "Table: 'Pull'; Fig. 404.2.4.1(a) shows the space on the side the door swings toward"),
        ("depth_mm", "text", "Table: perpendicular to doorway 60 in (1525 mm)"),
        ("beyond_latch_mm", "text+figure", "Table: 18 in (455 mm) parallel to doorway; Fig. 404.2.4.1(a) places it beyond the latch side, measured from the door face"),
    ))
    g.add("select_by_class", {"ifc_class": "IfcBuildingElement"}, provenance=P(("ifc_class", "default", "walls and other built elements obstruct")))
    g.add("select_by_class", {"ifc_class": "IfcFlowTerminal"}, provenance=P(("ifc_class", "default", "fixtures obstruct")))
    g.add("check_region_clear", {"regions": "n2", "obstacles": "n3", "requirement": "clear floor space 1525 deep, 455 beyond latch"}, provenance=P(("requirement", "text", "Table 404.2.4.1")))
    g.add("check_region_clear", {"regions": "n2", "obstacles": "n4", "requirement": "no fixture in the clear floor space"}, provenance=P(("requirement", "text", "Table 404.2.4.1")))
    g.outputs = ["n5", "n6"]
    return g


ALL = {"ADA-404.2.3": door_clear_width, "ADA-604.2": wc_location, "ADA-603.2.1": turning_space, "ADA-404.2.4.1": maneuvering_clearance}

if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "reference"
    out.mkdir(exist_ok=True)
    for cid, f in ALL.items():
        g = f()
        g.interpretation = "Hand-written reference graph (expert baseline), not produced by the agent."
        g.figure_findings = "See argument provenance."
        g.meta = {"backend": "reference", "model": "human", "text_variant": "text", "figures": [], "mode": "reference"}
        g.save(out / f"{cid}.rule.json")
        print("wrote", cid, g.provenance_stats())
