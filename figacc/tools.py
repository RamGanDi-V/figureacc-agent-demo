"""Atomic BIM tools the agent composes, organised by execution stage.

    Select -> Filter -> Relate -> Measure -> Construct -> Aggregate -> Check

The tools are general: none of them encodes a particular clause. What a clause adds is
the composition and the arguments, and many arguments (measuring datums, the shape and
size of a clear space, which side of a door) are read from the clause's figure. Every
call therefore records, per argument, where the value came from (text, figure, model
data, default). That provenance is part of the rule graph.

Tools refer to earlier results by node id ("n1", "n2", ...). Result kinds:
  elements  {"kind": "elements", "ids": [...]}
  pairs     {"kind": "pairs", "pairs": {src_id: tgt_id}, "details": {...}}
  values    {"kind": "values", "unit": "mm", "values": {key: float|None}, "details": {...}}
  regions   {"kind": "regions", "regions": {key: GeoJSON geometry|None}, "details": {...}}
  checks    {"kind": "checks", "results": {key: {"value": ..., "pass": bool|None}}}
Keys are IFC step ids of the element a value or region belongs to.
"""

from __future__ import annotations

import operator as op
import re
from dataclasses import dataclass
from typing import Any, Callable

import ifcopenshell.util.element as uel
import ifcopenshell.util.placement as upl
import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon, box, mapping, shape
from shapely.ops import unary_union

from .model import Model

Result = dict[str, Any]
STAGES = ["select", "filter", "relate", "measure", "construct", "aggregate", "check"]
SOURCES = ["text", "figure", "text+figure", "model_data", "default"]


class ToolError(Exception):
    """Raised for bad arguments; the message goes back to the agent so it can retry."""


@dataclass
class Tool:
    name: str
    stage: str
    description: str
    parameters: dict
    fn: Callable[..., Result]
    node_inputs: tuple[str, ...] = ()
    output: str = ""

    @property
    def out_kind(self) -> str:
        """Result kind this tool returns: elements, pairs, values, regions or checks."""
        return self.output.split()[0].rstrip(",") if self.output else ""

    @property
    def accepts(self) -> dict[str, list[str]]:
        """Result kinds each node-input argument takes (for type-checked wiring in the editor)."""
        return {k: INPUT_KINDS.get(self.name, {}).get(k, ["elements"]) for k in self.node_inputs}

    def schema(self, with_provenance: bool = True) -> dict:
        params = {k: v for k, v in self.parameters.items()}
        if with_provenance:
            params = {**params, "properties": {**params["properties"], "provenance": PROVENANCE}, "required": [*params["required"], "provenance"]}
        return {"name": self.name, "description": f"[{self.stage}] {self.description} Returns {self.output}.", "input_schema": params}


PROVENANCE = {
    "type": "array",
    "description": "For each non-node argument you set: where its value comes from. 'figure' when read from the "
    "figure (dimension lines, datums, shapes, sides), 'text' when stated in the clause text, 'text+figure' when both, "
    "'model_data' when chosen from the IFC inventory or earlier results, 'default' when neither source says.",
    "items": {
        "type": "object",
        "properties": {
            "arg": {"type": "string"},
            "source": {"type": "string", "enum": SOURCES},
            "evidence": {"type": "string", "description": "Short quote or description of what in the text/figure gives this value."},
        },
        "required": ["arg", "source", "evidence"],
        "additionalProperties": False,
    },
}

REGISTRY: dict[str, Tool] = {}


def tool(name, stage, description, properties, required, node_inputs=(), output=""):
    assert stage in STAGES

    def deco(fn):
        REGISTRY[name] = Tool(name, stage, description, {"type": "object", "properties": properties, "required": required, "additionalProperties": False}, fn, tuple(node_inputs), output)
        return fn

    return deco


NODE = {"type": "string", "description": "Id of an earlier node, e.g. 'n1'."}


def _get(results: dict[str, Result], node_id: str, *kinds: str) -> Result:
    if node_id not in results:
        raise ToolError(f"Unknown node '{node_id}'. Existing nodes: {sorted(results)}")
    r = results[node_id]
    if kinds and r["kind"] not in kinds:
        raise ToolError(f"Node '{node_id}' holds {r['kind']}, but this argument needs {' or '.join(kinds)}.")
    return r


def _ids(results, node_id) -> list[int]:
    return _get(results, node_id, "elements")["ids"]


def _elements(ids, **extra) -> Result:
    return {"kind": "elements", "ids": sorted(set(int(i) for i in ids)), **extra}


def _values(values: dict, details: dict | None = None, unit="mm", **extra) -> Result:
    return {"kind": "values", "unit": unit, "values": values, "details": details or {}, **extra}


def _fp(model: Model, i: int):
    g = model.geometry(int(i))
    return g.footprint if g is not None else None


def _local_frame(model: Model, el) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Origin, local X and local Y of an element's placement, in mm (plan)."""
    m = upl.get_local_placement(el.ObjectPlacement)
    origin = m[:2, 3] * model.length_to_mm
    return origin, m[:2, 0] / np.linalg.norm(m[:2, 0]), m[:2, 1] / np.linalg.norm(m[:2, 1])


# ============================================================================== 1. select


@tool(
    "select_by_class",
    "select",
    "Select every element of an IFC class (subclasses included), e.g. IfcDoor, IfcWall, IfcSpace, IfcSanitaryTerminal.",
    {"ifc_class": {"type": "string"}},
    ["ifc_class"],
    output="elements",
)
def select_by_class(model: Model, results, ifc_class: str) -> Result:
    try:
        els = model.ifc.by_type(ifc_class)
    except RuntimeError as e:
        raise ToolError(f"'{ifc_class}' is not an IFC class in schema {model.ifc.schema}.") from e
    return _elements(e.id() for e in els)


# ============================================================================== 2. filter

_STR_OPS = {
    "equals": lambda a, b: str(a).lower() == str(b).lower(),
    "contains": lambda a, b: str(b).lower() in str(a).lower(),
    "regex": lambda a, b: re.search(str(b), str(a), re.I) is not None,
}
_NUM_OPS = {">": op.gt, ">=": op.ge, "<": op.lt, "<=": op.le}
OPERATORS = {"type": "string", "enum": [*_STR_OPS, *_NUM_OPS]}


def _match(value, operator_name: str, target) -> bool:
    if value is None:
        return False
    if operator_name in _STR_OPS:
        return _STR_OPS[operator_name](value, target)
    try:
        return _NUM_OPS[operator_name](float(value), float(target))
    except (TypeError, ValueError, KeyError):
        return False


@tool(
    "filter_by_attribute",
    "filter",
    "Keep elements whose IFC attribute matches (Name, LongName, ObjectType, Description, PredefinedType).",
    {
        "input": NODE,
        "attribute": {"type": "string", "enum": ["Name", "LongName", "ObjectType", "Description", "PredefinedType"]},
        "operator": OPERATORS,
        "value": {"type": "string"},
    },
    ["input", "attribute", "operator", "value"],
    node_inputs=("input",),
    output="elements",
)
def filter_by_attribute(model: Model, results, input, attribute, operator, value) -> Result:
    keep = []
    for i in _ids(results, input):
        el = model.element(i)
        v = uel.get_predefined_type(el) if attribute == "PredefinedType" else getattr(el, attribute, None)
        if _match(v, operator, value):
            keep.append(i)
    return _elements(keep)


@tool(
    "filter_by_property",
    "filter",
    "Keep elements whose property-set value matches (type properties are inherited).",
    {"input": NODE, "pset": {"type": "string"}, "property": {"type": "string"}, "operator": OPERATORS, "value": {"type": "string"}},
    ["input", "pset", "property", "operator", "value"],
    node_inputs=("input",),
    output="elements",
)
def filter_by_property(model: Model, results, input, pset, property, operator, value) -> Result:
    return _elements(i for i in _ids(results, input) if _match(uel.get_pset(model.element(i), pset, property), operator, value))


@tool(
    "filter_by_material",
    "filter",
    "Keep elements with a material whose name matches (any material of the element: single material, layers of a "
    "layer set, constituents; materials of its type are inherited), e.g. operator 'matches' value 'carpet'.",
    {"input": NODE, "operator": OPERATORS, "value": {"type": "string"}},
    ["input", "operator", "value"],
    node_inputs=("input",),
    output="elements",
)
def filter_by_material(model: Model, results, input, operator, value) -> Result:
    return _elements(i for i in _ids(results, input) if any(_match(n, operator, value) for n in model.material_names(i)))


@tool(
    "filter_by_value",
    "filter",
    "Keep the elements whose computed value (from a measure or aggregate node) passes a comparison, e.g. doorways "
    "deeper than 610 mm. Use it when a requirement applies only to elements meeting a measured condition. "
    "'between' keeps threshold <= value <= threshold_max.",
    {"input": NODE, "operator": {"type": "string", "enum": [">=", "<=", ">", "<", "between"]}, "threshold": {"type": "number"}, "threshold_max": {"type": "number"}},
    ["input", "operator", "threshold"],
    node_inputs=("input",),
    output="elements",
)
def filter_by_value(model: Model, results, input, operator, threshold, threshold_max=None) -> Result:
    src = _get(results, input, "values")
    if operator == "between" and threshold_max is None:
        raise ToolError("operator 'between' needs threshold_max.")
    keep = []
    for k, v in src["values"].items():
        if v is None:
            continue
        ok = threshold <= v <= threshold_max if operator == "between" else _NUM_OPS[operator](v, threshold)
        if ok:
            keep.append(int(k))
    return _elements(keep, condition={"operator": operator, "threshold": threshold, "threshold_max": threshold_max, "unit": src.get("unit")})


@tool(
    "combine_sets",
    "filter",
    "Set operation on two element sets: 'union' (in a or b), 'intersection' (in both), 'difference' (in a, not in "
    "b). Use 'difference' to take exempted elements out of a set, e.g. obstacles minus the door closers an "
    "exception allows.",
    {"a": NODE, "b": NODE, "op": {"type": "string", "enum": ["union", "intersection", "difference"]}},
    ["a", "b", "op"],
    node_inputs=("a", "b"),
    output="elements",
)
def combine_sets(model: Model, results, a, b, op) -> Result:
    sa, sb = set(_ids(results, a)), set(_ids(results, b))
    return _elements({"union": sa | sb, "intersection": sa & sb, "difference": sa - sb}[op])


@tool(
    "filter_by_relation",
    "filter",
    "Keep elements that stand in a spatial relation to any element of a target set, judged in plan: "
    "contained_in (plan centre inside the target), intersects (footprints overlap), adjacent_to (footprints within "
    "tolerance_mm). Records the related target of each kept element.",
    {"input": NODE, "relation": {"type": "string", "enum": ["contained_in", "intersects", "adjacent_to"]}, "target": NODE, "tolerance_mm": {"type": "number"}},
    ["input", "relation", "target"],
    node_inputs=("input", "target"),
    output="elements (with the related target of each)",
)
def filter_by_relation(model: Model, results, input, relation, target, tolerance_mm=50.0) -> Result:
    tgts = [(t, _fp(model, t)) for t in _ids(results, target)]
    tgts = [(t, fp) for t, fp in tgts if fp is not None and not fp.is_empty]
    keep, rel = [], {}
    for i in _ids(results, input):
        g = model.geometry(i)
        if g is None:
            continue
        for t, fp in tgts:
            if t == i:
                continue
            ok = (
                fp.buffer(1.0).contains(Point(g.centroid[:2]))
                if relation == "contained_in"
                else g.footprint.intersection(fp).area > 1.0
                if relation == "intersects"
                else g.footprint.distance(fp) <= tolerance_mm
            )
            if ok:
                keep.append(i)
                rel[i] = t
                break
    return _elements(keep, related=rel)


# ============================================================================== 3. relate

_DIRS = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}


@tool(
    "relate_nearest",
    "relate",
    "Pair each source element with a target element, found by casting plan rays from the source centre along "
    "+x/-x/+y/-y. direction: 'any' = nearest hit; 'rear' = nearest hit overall (what the element backs onto); "
    "'side' = nearest hit perpendicular to the rear direction; or a fixed axis.",
    {"sources": NODE, "targets": NODE, "direction": {"type": "string", "enum": ["any", "rear", "side", *_DIRS]}},
    ["sources", "targets", "direction"],
    node_inputs=("sources", "targets"),
    output="pairs (source -> target)",
)
def relate_nearest(model: Model, results, sources, targets, direction) -> Result:
    tgts = [(t, _fp(model, t)) for t in _ids(results, targets)]
    tgts = [(t, fp) for t, fp in tgts if fp is not None and not fp.is_empty]
    if not tgts:
        raise ToolError("Target set has no geometry.")
    pairs, det = {}, {}
    for i in _ids(results, sources):
        g = model.geometry(i)
        if g is None:
            continue
        c = g.centroid[:2]
        hits = {}
        for k, (dx, dy) in _DIRS.items():
            ray = LineString([c, (c[0] + dx * 100000, c[1] + dy * 100000)])
            best = None
            for t, fp in tgts:
                if t == i:
                    continue
                inter = ray.intersection(fp)
                if not inter.is_empty:
                    d = Point(c).distance(inter)
                    if best is None or d < best[1]:
                        best = (t, d)
            if best:
                hits[k] = best
        if not hits:
            continue
        rear = min(hits, key=lambda k: hits[k][1])
        if direction in ("any", "rear"):
            pick = rear
        elif direction == "side":
            perp = [k for k in (["+y", "-y"] if rear in ("+x", "-x") else ["+x", "-x"]) if k in hits]
            pick = min(perp, key=lambda k: hits[k][1]) if perp else None
        else:
            pick = direction if direction in hits else None
        if pick:
            pairs[i] = hits[pick][0]
            det[i] = {"direction": pick, "rear_direction": rear, "target": model.element(hits[pick][0]).Name}
    return {"kind": "pairs", "pairs": pairs, "details": det}


@tool(
    "relate_container",
    "relate",
    "Pair each source element with the target element whose plan footprint contains the source's plan centre "
    "(e.g. the space an element stands in). Where several targets contain it, the smallest one is taken.",
    {"sources": NODE, "targets": NODE},
    ["sources", "targets"],
    node_inputs=("sources", "targets"),
    output="pairs (source -> target)",
)
def relate_container(model: Model, results, sources, targets) -> Result:
    tgts = [(t, _fp(model, t)) for t in _ids(results, targets)]
    tgts = [(t, fp) for t, fp in tgts if fp is not None and not fp.is_empty]
    if not tgts:
        raise ToolError("Target set has no geometry.")
    pairs, det = {}, {}
    for i in _ids(results, sources):
        g = model.geometry(i)
        if g is None:
            continue
        c = Point(g.centroid[:2])
        hit = [(t, fp) for t, fp in tgts if t != i and fp.buffer(1e-3).contains(c)]
        if hit:
            t = min(hit, key=lambda x: x[1].area)[0]
            pairs[i] = t
            det[i] = {"target": model.element(t).Name}
    return {"kind": "pairs", "pairs": pairs, "details": det}


# ============================================================================== 4. measure


def _door_props(door):
    lining = panel = None
    dtype = uel.get_type(door)
    sets = list(getattr(dtype, "HasPropertySets", None) or []) if dtype else []
    for rel in getattr(door, "IsDefinedBy", []) or []:
        if rel.is_a("IfcRelDefinesByProperties"):
            sets.append(rel.RelatingPropertyDefinition)
    for s in sets:
        if s.is_a("IfcDoorLiningProperties"):
            lining = s
        elif s.is_a("IfcDoorPanelProperties"):
            panel = s
    return lining, panel


WIDTH_DATUMS = ["overall", "between_linings", "door_face_to_stop", "bbox_plan_min", "bbox_plan_max"]


@tool(
    "measure_width",
    "measure",
    "Width of each element in mm between two reference faces (the datum). For doors and windows: 'overall' = "
    "nominal overall width; 'between_linings' = between the two frame (lining) faces; 'door_face_to_stop' = from the "
    "face of the leaf opened 90 degrees to the opposite stop (leaf thickness deducted). For any element: "
    "'bbox_plan_min' / 'bbox_plan_max' = shorter / longer plan side of its bounding box.",
    {"input": NODE, "datum": {"type": "string", "enum": WIDTH_DATUMS}},
    ["input", "datum"],
    node_inputs=("input",),
    output="values (mm)",
)
def measure_width(model: Model, results, input, datum) -> Result:
    vals, det = {}, {}
    s = model.length_to_mm
    for i in _ids(results, input):
        el = model.element(i)
        if datum.startswith("bbox"):
            g = model.geometry(i)
            if g is None:
                vals[i] = None
                continue
            sx, sy = (g.bbox_max - g.bbox_min)[:2]
            vals[i] = round(float(min(sx, sy) if datum == "bbox_plan_min" else max(sx, sy)), 1)
            det[i] = {"size_x": round(float(sx), 1), "size_y": round(float(sy), 1)}
            continue
        if not (el.is_a("IfcDoor") or el.is_a("IfcWindow")) or el.OverallWidth is None:
            raise ToolError(f"Datum '{datum}' needs doors or windows with OverallWidth; element {i} is {el.is_a()}.")
        lining, panel = _door_props(el)
        overall = el.OverallWidth * s
        lt = (lining.LiningThickness or 0) * s if lining else 0.0
        pt = (panel.PanelDepth or 0) * s if panel else 0.0
        v = {"overall": overall, "between_linings": overall - 2 * lt, "door_face_to_stop": overall - 2 * lt - pt}[datum]
        vals[i] = round(v, 1)
        det[i] = {"overall_width": overall, "lining_thickness": lt, "leaf_thickness": pt}
    return _values(vals, det)


DEPTH_DATUMS = ["opening_depth", "lining_depth"]


def _opening_depth(model: Model, el, i) -> tuple[float | None, dict]:
    """Depth of the opening a door or window sits in: the extent, across the element (its local Y),
    of the walls at its jambs, within a strip 150 mm wider than the element on each side."""
    w = (el.OverallWidth or 0) * model.length_to_mm if hasattr(el, "OverallWidth") else 0
    g = model.geometry(i)
    if not w and g is not None:
        w = float(max((g.bbox_max - g.bbox_min)[:2]))
    o, ux, uy = _local_frame(model, el)
    strip = Polygon([tuple(o + ux * u + uy * v) for u, v in ((-150, -3000), (w + 150, -3000), (w + 150, 3000), (-150, 3000))])
    vs, walls = [], []
    for wl in model.ifc.by_type("IfcWall"):
        fp = _fp(model, wl.id())
        if fp is None or not fp.intersects(strip):
            continue
        part = fp.intersection(strip)
        fpd = _fp(model, i)
        if fpd is not None and part.distance(fpd) > 60:
            continue
        coords = np.array([c for geom in getattr(part, "geoms", [part]) for c in geom.exterior.coords]) if not part.is_empty else np.empty((0, 2))
        if len(coords):
            vs += list((coords - o) @ uy)
            walls.append(wl.Name)
    if not vs:
        return None, {"walls": []}
    return round(float(max(vs) - min(vs)), 1), {"walls": walls, "v_min": round(float(min(vs)), 1), "v_max": round(float(max(vs)), 1)}


@tool(
    "measure_depth",
    "measure",
    "Depth in mm of the opening each door or window sits in, measured through the wall (perpendicular to its "
    "width). datum: 'opening_depth' = extent of the walls at the jambs (reveals and thick walls included), from the "
    "model geometry; 'lining_depth' = depth of the door / window frame (lining) from its properties.",
    {"input": NODE, "datum": {"type": "string", "enum": DEPTH_DATUMS}},
    ["input", "datum"],
    node_inputs=("input",),
    output="values (mm)",
)
def measure_depth(model: Model, results, input, datum) -> Result:
    vals, det = {}, {}
    for i in _ids(results, input):
        el = model.element(i)
        if datum == "lining_depth":
            lining, _ = _door_props(el)
            vals[i] = round(lining.LiningDepth * model.length_to_mm, 1) if lining and lining.LiningDepth else None
            det[i] = {"source": "IfcDoorLiningProperties.LiningDepth" if vals[i] is not None else "no lining properties"}
        else:
            vals[i], det[i] = _opening_depth(model, el, i)
    return _values(vals, det)


@tool(
    "measure_distance",
    "measure",
    "Plan distance in mm for each pair from a relate node: from the source's datum to the target's nearest face. "
    "from_datum: 'centerline' = the source's centre line (plan centre); 'near_face' = the source face nearest the target.",
    {"pairs": NODE, "from_datum": {"type": "string", "enum": ["centerline", "near_face"]}},
    ["pairs", "from_datum"],
    node_inputs=("pairs",),
    output="values (mm), keyed by source",
)
def measure_distance(model: Model, results, pairs, from_datum) -> Result:
    p = _get(results, pairs, "pairs")
    vals, det, viz = {}, {}, {}
    for src, tgt in p["pairs"].items():
        gs, ft = model.geometry(int(src)), _fp(model, tgt)
        if gs is None or ft is None:
            vals[src] = None
            continue
        a = Point(gs.centroid[:2]) if from_datum == "centerline" else gs.footprint
        d = a.distance(ft)
        p1, p2 = shapely.ops.nearest_points(a, ft)
        vals[src] = round(float(d), 1)
        det[src] = {"to": model.element(int(tgt)).Name}
        viz[src] = {"line": [round(p1.x, 1), round(p1.y, 1), round(p2.x, 1), round(p2.y, 1)]}
    return _values(vals, det, viz=viz)


@tool(
    "measure_height",
    "measure",
    "Height in mm of each element: 'top' = top above its storey floor (z of highest point), 'bottom' = underside "
    "above floor, 'extent' = top minus bottom.",
    {"input": NODE, "datum": {"type": "string", "enum": ["top", "bottom", "extent"]}},
    ["input", "datum"],
    node_inputs=("input",),
    output="values (mm)",
)
def measure_height(model: Model, results, input, datum) -> Result:
    vals = {}
    for i in _ids(results, input):
        g = model.geometry(i)
        if g is None:
            vals[i] = None
            continue
        vals[i] = round(float({"top": g.bbox_max[2], "bottom": g.bbox_min[2], "extent": g.bbox_max[2] - g.bbox_min[2]}[datum]), 1)
    return _values(vals)


@tool(
    "measure_layer_thickness",
    "measure",
    "Thickness in mm of an element's material layer set (walls, slabs, coverings), summed over the layers whose "
    "material or layer name matches the regular expression `layers` (case-insensitive); '.*' = whole build-up. "
    "Which layers count is the measuring datum: e.g. only the pile of a carpet ('pile') versus pile + backing + pad "
    "('.*'). Elements without a layer set, or with no matching layer, give no value. Details list every layer and "
    "whether it was counted.",
    {"input": NODE, "layers": {"type": "string", "description": "Regex on material / layer names, e.g. 'pile' or 'pile|backing' or '.*'."}},
    ["input", "layers"],
    node_inputs=("input",),
    output="values (mm)",
)
def measure_layer_thickness(model: Model, results, input, layers) -> Result:
    try:
        rx = re.compile(layers or ".*", re.I)
    except re.error as e:
        raise ToolError(f"Bad regular expression for layers: {e}") from e
    vals, det = {}, {}
    for i in _ids(results, input):
        ls = model.material_layers(i)
        used = [l for l in ls if rx.search(f"{l['material']} {l['name']} {l['category']}")]
        vals[i] = round(sum(l["thickness_mm"] for l in used), 2) if used else None
        det[i] = {"layers": [{**l, "counted": l in used} for l in ls]} if ls else {"layers": [], "note": "no material layer set"}
    return _values(vals, det)


def _rect(geom) -> tuple[float, float, float]:
    """Minimum rotated bounding rectangle of a plan shape: (short side, long side, plan angle of the long side in deg, 0-180)."""
    r = geom.minimum_rotated_rectangle
    xy = np.asarray(r.exterior.coords)[:4] if r.geom_type == "Polygon" else np.zeros((4, 2))
    e1, e2 = xy[1] - xy[0], xy[2] - xy[1]
    l1, l2 = float(np.linalg.norm(e1)), float(np.linalg.norm(e2))
    long_vec = e1 if l1 >= l2 else e2
    ang = float(np.degrees(np.arctan2(long_vec[1], long_vec[0]))) % 180.0
    return min(l1, l2), max(l1, l2), ang


def _holes(model: Model, i: int) -> list:
    fp = _fp(model, i)
    if fp is None or fp.is_empty:
        return []
    polys = list(fp.geoms) if hasattr(fp, "geoms") else [fp]
    return [Polygon(r) for p in polys if p.geom_type == "Polygon" for r in p.interiors if Polygon(r).area > 1.0]


_OPENING_DIMS = {"short_side": "mm", "long_side": "mm", "diagonal": "mm", "area": "mm2", "aspect_ratio": "ratio"}


@tool(
    "measure_openings",
    "measure",
    "Openings through each element in plan: the holes inside its footprint (e.g. the openings of a grate, cover or "
    "perforated plate). Each opening is fitted with its minimum bounding rectangle. dimension: 'short_side', "
    "'long_side', 'diagonal' (of that rectangle), 'area' (of the opening, mm2) or 'aspect_ratio' (long / short side). "
    "The value per element is the largest over its openings. Elements without openings give no value. Details list "
    "every opening with its sides and the plan direction of its long side.",
    {"input": NODE, "dimension": {"type": "string", "enum": list(_OPENING_DIMS)}},
    ["input", "dimension"],
    node_inputs=("input",),
    output="values (mm, mm2 or ratio)",
)
def measure_openings(model: Model, results, input, dimension) -> Result:
    if dimension not in _OPENING_DIMS:
        raise ToolError(f"dimension must be one of {list(_OPENING_DIMS)}")
    vals, det = {}, {}
    for i in _ids(results, input):
        ops = []
        for h in _holes(model, i):
            a, b, ang = _rect(h)
            ops.append({"short_side": round(a, 1), "long_side": round(b, 1), "diagonal": round(float(np.hypot(a, b)), 1), "area": round(h.area, 1),
                        "aspect_ratio": round(b / a, 1) if a > 0 else None, "long_side_direction_deg": round(ang, 1)})
        v = [o[dimension] for o in ops if o[dimension] is not None]
        vals[i] = max(v) if v else None
        det[i] = {"openings": len(ops), "examples": ops[:4]} if ops else {"openings": 0, "note": "no openings in plan"}
    return _values(vals, det, unit=_OPENING_DIMS[dimension])


def _axis_deg(model: Model, i: int, axis: str) -> float | None:
    if axis == "opening_long_axis":
        hs = _holes(model, i)
        if not hs:
            return None
        a, b, ang = _rect(max(hs, key=lambda h: h.area))
        return ang
    fp = _fp(model, i)
    if fp is None or fp.is_empty:
        return None
    a, b, ang = _rect(fp)
    return ang if axis == "long_axis" else (ang + 90.0) % 180.0


_AXES = ["long_axis", "short_axis", "opening_long_axis"]


@tool(
    "measure_angle",
    "measure",
    "Plan angle in degrees (0-90) between an axis of each source element and an axis of its paired target element "
    "(pairs from a relate node). Axes: 'long_axis' / 'short_axis' = long or short side of the element's minimum "
    "bounding rectangle in plan; 'opening_long_axis' = long side of the element's largest opening (see measure_openings).",
    {"pairs": NODE, "source_axis": {"type": "string", "enum": _AXES}, "target_axis": {"type": "string", "enum": _AXES}},
    ["pairs", "source_axis", "target_axis"],
    node_inputs=("pairs",),
    output="values (deg)",
)
def measure_angle(model: Model, results, pairs, source_axis, target_axis) -> Result:
    src = _get(results, pairs, "pairs")
    vals, det = {}, {}
    for s_, t_ in src["pairs"].items():
        a, b = _axis_deg(model, int(s_), source_axis), _axis_deg(model, int(t_), target_axis)
        if a is None or b is None:
            vals[int(s_)] = None
            det[int(s_)] = {"note": "axis not found", "target": model.element(int(t_)).Name}
            continue
        d = abs(a - b) % 180.0
        d = min(d, 180.0 - d)
        vals[int(s_)] = round(d, 1)
        det[int(s_)] = {"source_axis_deg": round(a, 1), "target_axis_deg": round(b, 1), "target": model.element(int(t_)).Name}
    return _values(vals, det, unit="deg")


def _supports(model: Model, i: int, tol: float = 1.0) -> list:
    """Plan centres of the places where an element touches other building elements (its attachment points)."""
    g = model.geometry(i)
    fp = _fp(model, i)
    if g is None or fp is None or fp.is_empty:
        return []
    z0, z1 = g.bbox_min[2], g.bbox_max[2]
    strips = []
    for el in model.ifc.by_type("IfcElement"):
        j = el.id()
        if j == int(i) or el.is_a("IfcOpeningElement"):
            continue
        h = model.geometry(j)
        if h is None or h.bbox_max[2] < z0 - tol or h.bbox_min[2] > z1 + tol:
            continue
        ofp = h.footprint
        if ofp.is_empty or ofp.distance(fp) > tol or ofp.intersection(fp).area > 0.5 * fp.area:
            continue
        c = fp.intersection(ofp.buffer(tol))
        if not c.is_empty and c.area > 0:
            strips.append(c)
    if not strips:
        return []
    u = unary_union(strips)
    parts = list(u.geoms) if hasattr(u, "geoms") else [u]
    return [np.array(p.centroid.coords[0]) for p in parts if p.area > 0]


_POINTS = ["nearest_point", "farthest_point", "centre", "nearest_support", "farthest_support"]


@tool(
    "measure_offset",
    "measure",
    "Plan distance in mm from the paired target element (pairs from a relate node) to a point of each source element, "
    "measured to the target's footprint (perpendicular to its face). point: 'nearest_point' / 'farthest_point' = the "
    "source's closest / farthest geometry; 'centre' = centre of its bounding box; 'nearest_support' / "
    "'farthest_support' = the closest / farthest of its supports, i.e. the centres of the places where it touches "
    "other building elements.",
    {"pairs": NODE, "point": {"type": "string", "enum": _POINTS}},
    ["pairs", "point"],
    node_inputs=("pairs",),
    output="values (mm)",
)
def measure_offset(model: Model, results, pairs, point) -> Result:
    if point not in _POINTS:
        raise ToolError(f"point must be one of {_POINTS}")
    src = _get(results, pairs, "pairs")
    vals, det = {}, {}
    for s_, t_ in src["pairs"].items():
        s_, t_ = int(s_), int(t_)
        tfp, g = _fp(model, t_), model.geometry(s_)
        if tfp is None or g is None:
            vals[s_] = None
            continue
        if point == "centre":
            pts = [g.centroid[:2]]
        elif point.endswith("support"):
            pts = _supports(model, s_)
        else:
            pts = [v[:2] for v in g.verts]
        ds = [tfp.distance(Point(p)) for p in pts]
        if not ds:
            vals[s_] = None
            det[s_] = {"note": "no supports found" if point.endswith("support") else "no geometry", "target": model.element(t_).Name}
            continue
        v = max(ds) if point.startswith("farthest") else min(ds)
        vals[s_] = round(float(v), 1)
        det[s_] = {"target": model.element(t_).Name, "candidates": len(ds)}
    return _values(vals, det)


@tool(
    "measure_length",
    "measure",
    "Length in mm of each element in plan. between: 'overall' = long side of its minimum bounding rectangle; "
    "'supports' = distance between its two outermost supports (centres of the places where it touches other "
    "building elements).",
    {"input": NODE, "between": {"type": "string", "enum": ["overall", "supports"]}},
    ["input", "between"],
    node_inputs=("input",),
    output="values (mm)",
)
def measure_length(model: Model, results, input, between) -> Result:
    vals, det = {}, {}
    for i in _ids(results, input):
        if between == "supports":
            sp = _supports(model, i)
            if len(sp) < 2:
                vals[i] = None
                det[i] = {"supports": len(sp), "note": "fewer than two supports"}
                continue
            d = max(float(np.linalg.norm(a - b)) for a in sp for b in sp)
            vals[i] = round(d, 1)
            det[i] = {"supports": len(sp)}
        else:
            fp = _fp(model, i)
            if fp is None or fp.is_empty:
                vals[i] = None
                continue
            vals[i] = round(_rect(fp)[1], 1)
    return _values(vals, det)


@tool(
    "measure_area",
    "measure",
    "Plan area in m2 of each element (spaces) or region.",
    {"input": NODE},
    ["input"],
    node_inputs=("input",),
    output="values (m2)",
)
def measure_area(model: Model, results, input) -> Result:
    r = _get(results, input, "elements", "regions")
    if r["kind"] == "regions":
        return _values({k: round(shape(g).area / 1e6, 3) if g else 0.0 for k, g in r["regions"].items()}, unit="m2")
    return _values({i: round(_fp(model, i).area / 1e6, 3) if _fp(model, i) is not None else None for i in r["ids"]}, unit="m2")


# ============================================================================== 5. construct


def _regions(regions: dict, details=None, **extra) -> Result:
    return {"kind": "regions", "regions": {k: (mapping(g) if g is not None and not g.is_empty else None) for k, g in regions.items()}, "details": details or {}, **extra}


@tool(
    "construct_free_area",
    "construct",
    "Free floor area of each space: its plan minus the footprints of obstacle elements. Obstacles whose underside "
    "is at or above ignore_obstacles_above_mm are not subtracted (e.g. knee and toe clearance under a lavatory).",
    {"spaces": NODE, "obstacles": NODE, "ignore_obstacles_above_mm": {"type": "number"}},
    ["spaces", "obstacles"],
    node_inputs=("spaces", "obstacles"),
    output="regions, keyed by space",
)
def construct_free_area(model: Model, results, spaces, obstacles, ignore_obstacles_above_mm=None) -> Result:
    obs = []
    for i in _ids(results, obstacles):
        g = model.geometry(i)
        if g is None:
            continue
        if ignore_obstacles_above_mm is not None and g.bbox_min[2] >= ignore_obstacles_above_mm:
            continue
        obs.append(g.footprint)
    ou = unary_union(obs) if obs else None
    out, det = {}, {}
    for s in _ids(results, spaces):
        fp = _fp(model, s)
        if fp is None:
            continue
        free = fp.difference(ou) if ou is not None else fp
        out[s] = free
        det[s] = {"area_m2": round(free.area / 1e6, 2), "obstacles_subtracted": len(obs)}
    return _regions(out, det)


@tool(
    "construct_turning_space",
    "construct",
    "Try to place a wheelchair turning space of the given shape and size inside each free-area region. "
    "circle: diameter_mm. The region is empty where it does not fit; details give the largest circle that fits.",
    {"regions": NODE, "shape": {"type": "string", "enum": ["circle"]}, "diameter_mm": {"type": "number"}},
    ["regions", "shape", "diameter_mm"],
    node_inputs=("regions",),
    output="regions (placed turning space or empty), keyed like the input",
)
def construct_turning_space(model: Model, results, regions, shape, diameter_mm) -> Result:
    src = _get(results, regions, "regions")
    out, det = {}, {}
    for k, gj in src["regions"].items():
        if not gj:
            out[k], det[k] = None, {"max_diameter_mm": 0.0}
            continue
        free = shapely.geometry.shape(gj)
        mic = shapely.maximum_inscribed_circle(free, tolerance=1.0)
        c = np.array(mic.coords[0])
        r = float(np.linalg.norm(np.array(mic.coords[1]) - c))
        det[k] = {"max_diameter_mm": round(2 * r, 1), "required_mm": diameter_mm}
        out[k] = Point(c).buffer(diameter_mm / 2, quad_segs=32) if 2 * r + 0.5 >= diameter_mm else None
    return _regions(out, det)


@tool(
    "construct_clear_space",
    "construct",
    "Rectangular clear floor space at each anchor element (doors), for a front approach. It starts at the door's "
    "face on the given side and runs depth_mm away from it; along the door it covers the door width plus "
    "beyond_latch_mm on the latch side and beyond_hinge_mm on the hinge side. side 'swing' = the side the leaf opens "
    "toward (pull side; local +Y in IFC), 'non_swing' = the push side. Latch side comes from the door's OperationType "
    "(SINGLE_SWING_LEFT: hinge at local -X, latch at +X).",
    {
        "anchors": NODE,
        "side": {"type": "string", "enum": ["swing", "non_swing"]},
        "depth_mm": {"type": "number"},
        "beyond_latch_mm": {"type": "number"},
        "beyond_hinge_mm": {"type": "number"},
    },
    ["anchors", "side", "depth_mm"],
    node_inputs=("anchors",),
    output="regions, keyed by anchor",
)
def construct_clear_space(model: Model, results, anchors, side, depth_mm, beyond_latch_mm=0.0, beyond_hinge_mm=0.0) -> Result:
    out, det = {}, {}
    for i in _ids(results, anchors):
        el, g = model.element(i), model.geometry(i)
        if g is None or el.ObjectPlacement is None:
            continue
        o, ex, ey = _local_frame(model, el)
        loc = (g.verts[:, :2] - o) @ np.vstack([ex, ey]).T  # door geometry in its own frame
        x0, x1 = float(loc[:, 0].min()), float(loc[:, 0].max())
        optype = getattr(el, "OperationType", None) or getattr(uel.get_type(el), "OperationType", None) or "SINGLE_SWING_LEFT"
        latch_pos_x = "RIGHT" not in str(optype)
        lo = x0 - (beyond_hinge_mm if latch_pos_x else beyond_latch_mm)
        hi = x1 + (beyond_latch_mm if latch_pos_x else beyond_hinge_mm)
        y = float(loc[:, 1].max()) if side == "swing" else float(loc[:, 1].min())
        y2 = y + (depth_mm if side == "swing" else -depth_mm)
        out[i] = Polygon([tuple(o + a * ex + b * ey) for a, b in [(lo, y), (hi, y), (hi, y2), (lo, y2)]])
        det[i] = {"side": side, "depth_mm": depth_mm, "width_mm": round(hi - lo, 1), "operation": str(optype)}
    return _regions(out, det)


@tool(
    "construct_door_rect",
    "construct",
    "Rectangular floor region on one side of each door, placed in the door's own frame. Along the doorway (axis u, "
    "running from the hinge-side jamb toward the latch-side jamb) it runs from from_ref + from_mm to to_ref + to_mm, "
    "where a ref is the hinge-side or the latch-side jamb (edge of the door opening) and an offset is along u "
    "(negative = toward / past the hinge side, positive = toward / past the latch side). Across the doorway it "
    "starts at the wall face on the given side and runs depth_mm away from the wall. side 'swing' = the side the "
    "leaf opens toward (pull side), 'non_swing' = the push side. Hinge and latch sides come from the door's "
    "OperationType.",
    {
        "anchors": NODE,
        "side": {"type": "string", "enum": ["swing", "non_swing"]},
        "from_ref": {"type": "string", "enum": ["hinge_jamb", "latch_jamb"]},
        "from_mm": {"type": "number"},
        "to_ref": {"type": "string", "enum": ["hinge_jamb", "latch_jamb"]},
        "to_mm": {"type": "number"},
        "depth_mm": {"type": "number"},
    },
    ["anchors", "side", "from_ref", "from_mm", "to_ref", "to_mm", "depth_mm"],
    node_inputs=("anchors",),
    output="regions, keyed by door",
)
def construct_door_rect(model: Model, results, anchors, side, from_ref, from_mm, to_ref, to_mm, depth_mm) -> Result:
    out, det = {}, {}
    for i in _ids(results, anchors):
        el, g = model.element(i), model.geometry(i)
        if g is None or el.ObjectPlacement is None or not el.is_a("IfcDoor"):
            raise ToolError(f"construct_door_rect needs doors; element {i} is {el.is_a()}.")
        o, ex, ey = _local_frame(model, el)
        loc = (g.verts[:, :2] - o) @ np.vstack([ex, ey]).T
        x0, x1 = float(loc[:, 0].min()), float(loc[:, 0].max())
        optype = str(getattr(el, "OperationType", None) or getattr(uel.get_type(el), "OperationType", None) or "SINGLE_SWING_LEFT")
        hinge_low = "RIGHT" not in optype  # SINGLE_SWING_LEFT: hinge at local -X
        sign = 1.0 if hinge_low else -1.0  # local x per unit of u
        jamb = {"hinge_jamb": x0 if hinge_low else x1, "latch_jamb": x1 if hinge_low else x0}
        a = jamb[from_ref] + sign * float(from_mm)
        b = jamb[to_ref] + sign * float(to_mm)
        _, d = _opening_depth(model, el, i)
        if "v_min" in d:
            vf = d["v_max"] if side == "swing" else d["v_min"]
        else:
            vf = float(loc[:, 1].max()) if side == "swing" else float(loc[:, 1].min())
        v2 = vf + (depth_mm if side == "swing" else -depth_mm)
        lo, hi = min(a, b), max(a, b)
        if hi - lo < 1.0:
            raise ToolError("The rectangle has no length along the doorway (from and to coincide).")
        out[i] = Polygon([tuple(o + p * ex + q * ey) for p, q in [(lo, vf), (hi, vf), (hi, v2), (lo, v2)]])
        det[i] = {"side": side, "length_mm": round(hi - lo, 1), "depth_mm": depth_mm, "doorway_mm": round(x1 - x0, 1), "operation": optype}
    return _regions(out, det)


@tool(
    "construct_clear_opening",
    "construct",
    "The clear opening of each door as a region: in plan, across the door between two datums (as in measure_width: "
    "'door_face_to_stop' = leaf opened 90 degrees to the stop, 'between_linings' = frame face to frame face) and "
    "through the full depth of the opening (walls and reveals at the jambs); in height, from z_min_mm to z_max_mm "
    "above the floor (a height band, e.g. 0-865 or 865-2030). Use with measure_projection for objects that "
    "project into a clear width.",
    {"doors": NODE, "datum": {"type": "string", "enum": ["door_face_to_stop", "between_linings"]}, "z_min_mm": {"type": "number"}, "z_max_mm": {"type": "number"}},
    ["doors", "datum", "z_min_mm", "z_max_mm"],
    node_inputs=("doors",),
    output="regions, keyed by door (with height band)",
)
def construct_clear_opening(model: Model, results, doors, datum, z_min_mm, z_max_mm) -> Result:
    if z_max_mm <= z_min_mm:
        raise ToolError("z_max_mm must be above z_min_mm.")
    out, det = {}, {}
    s = model.length_to_mm
    for i in _ids(results, doors):
        el = model.element(i)
        if not el.is_a("IfcDoor") or el.OverallWidth is None:
            raise ToolError(f"construct_clear_opening needs doors with OverallWidth; element {i} is {el.is_a()}.")
        lining, panel = _door_props(el)
        w = el.OverallWidth * s
        lt = (lining.LiningThickness or 0) * s if lining else 0.0
        pt = (panel.PanelDepth or 0) * s if panel else 0.0
        optype = str(getattr(el, "OperationType", None) or getattr(uel.get_type(el), "OperationType", None) or "SINGLE_SWING_LEFT")
        hinge_low = "RIGHT" not in optype  # SINGLE_SWING_LEFT: hinge at local -X, the open leaf stands there
        leaf = pt if datum == "door_face_to_stop" else 0.0
        u0, u1 = (lt + leaf, w - lt) if hinge_low else (lt, w - lt - leaf)
        _, d = _opening_depth(model, el, i)
        v0, v1 = (d["v_min"], d["v_max"]) if "v_min" in d else (-50.0, 150.0)
        o, ex, ey = _local_frame(model, el)
        out[i] = Polygon([tuple(o + a * ex + b * ey) for a, b in [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]])
        det[i] = {"datum": datum, "width_mm": round(u1 - u0, 1), "depth_mm": round(v1 - v0, 1), "z_min_mm": z_min_mm, "z_max_mm": z_max_mm, "axis": [float(ex[0]), float(ex[1])], "origin": [float(o[0]), float(o[1])], "u0": round(u0, 1), "u1": round(u1, 1)}
    return _regions(out, det)


@tool(
    "construct_shape",
    "construct",
    "A plan shape (polygon) in its own local coordinates, in mm, from its corner points in order, e.g. "
    "[[0,0],[1000,0],[1000,500],[0,500]]. Use it to build a required clear space of any form; place it with "
    "place_shape.",
    {"vertices_mm": {"type": "array", "items": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}, "minItems": 3}},
    ["vertices_mm"],
    output="regions: one local shape, keyed 'shape'",
)
def construct_shape(model: Model, results, vertices_mm) -> Result:
    try:
        poly = Polygon([(float(x), float(y)) for x, y in vertices_mm])
    except (TypeError, ValueError) as e:
        raise ToolError(f"vertices_mm must be a list of [x, y] pairs: {e}") from e
    if not poly.is_valid or poly.area < 1.0:
        raise ToolError("The vertices do not form a valid polygon (give the corners in order, without self-crossing).")
    minx, miny, maxx, maxy = poly.bounds
    return _regions({"shape": poly}, {"shape": {"local": True, "area_m2": round(poly.area / 1e6, 3), "bbox_mm": [round(maxx - minx, 1), round(maxy - miny, 1)], "vertices": len(poly.exterior.coords) - 1}})


@tool(
    "place_shape",
    "construct",
    "Try to place a local shape (from construct_shape) inside each region (e.g. free floor areas), searching "
    "positions on a grid of step_mm and rotations in steps of rotation_step_deg. The region is empty where the "
    "shape does not fit anywhere; otherwise it is the placed shape.",
    {"regions": NODE, "shape": NODE, "rotation_step_deg": {"type": "number"}, "step_mm": {"type": "number"}},
    ["regions", "shape"],
    node_inputs=("regions", "shape"),
    output="regions (placed shape or empty), keyed like the input regions",
)
def place_shape(model: Model, results, regions, shape, rotation_step_deg=90.0, step_mm=25.0) -> Result:
    import shapely.affinity as aff

    src = _get(results, regions, "regions")
    shp = _get(results, shape, "regions")
    if len(shp["regions"]) != 1:
        raise ToolError("shape must be a node holding one shape (construct_shape).")
    local = globals()["shape"](next(iter(shp["regions"].values())))
    step = max(5.0, float(step_mm))
    rstep = float(rotation_step_deg) if rotation_step_deg else 360.0
    angles = [a for a in np.arange(0.0, 360.0, max(1.0, rstep))]
    out, det = {}, {}
    for k, gj in src["regions"].items():
        if not gj:
            out[k], det[k] = None, {"fits": False}
            continue
        free = globals()["shape"](gj)
        fprep = free.buffer(1.0)
        shapely.prepare(fprep)
        fx0, fy0, fx1, fy1 = free.bounds
        found = None
        for a in angles:
            rot = aff.rotate(local, a, origin=(0, 0))
            rx0, ry0, rx1, ry1 = rot.bounds
            w, h = rx1 - rx0, ry1 - ry0
            if w > fx1 - fx0 + 1 or h > fy1 - fy0 + 1:
                continue
            xs = sorted(set(np.arange(fx0, fx1 - w + 1e-6, step).tolist() + [fx1 - w]))
            ys = sorted(set(np.arange(fy0, fy1 - h + 1e-6, step).tolist() + [fy1 - h]))
            for x in xs:
                for y in ys:
                    cand = aff.translate(rot, x - rx0, y - ry0)
                    if fprep.contains(cand):
                        found = (cand, a)
                        break
                if found:
                    break
            if found:
                break
        out[k] = found[0] if found else None
        det[k] = {"fits": bool(found), "rotation_deg": float(found[1]) if found else None}
    return _regions(out, det)


def _clip_below(tri: np.ndarray, z: float) -> np.ndarray:
    """Part of a triangle (3 x 3) below the plane at height z (Sutherland-Hodgman), as a polygon's vertices."""
    out = []
    for a, b in zip(tri, np.roll(tri, -1, axis=0)):
        ina, inb = a[2] < z, b[2] < z
        if ina:
            out.append(a)
        if ina != inb:
            t = (z - a[2]) / (b[2] - a[2])
            out.append(a + t * (b - a))
    return np.array(out)


def _plan_below(g, z: float):
    """Plan projection of the part of an element's geometry below height z."""
    polys = []
    for f in g.faces:
        c = _clip_below(g.verts[f], z)
        if len(c) >= 3:
            p = Polygon(c[:, :2])
            if p.area > 1e-3:
                polys.append(p)
    return unary_union(polys).buffer(0) if polys else Polygon()


_FLOOR_TOL = 50.0  # an element closer than this to the floor stands on it


@tool(
    "construct_headroom_region",
    "construct",
    "For each overhead element, the plan region inside the spaces where the vertical clearance (from the space's "
    "floor up to the underside of the element) is below height_mm. Where the element stands on the floor (no "
    "clearance at all) is not part of the region. Elements with no such region are left out.",
    {"spaces": NODE, "obstacles": NODE, "height_mm": {"type": "number"}},
    ["spaces", "obstacles", "height_mm"],
    node_inputs=("spaces", "obstacles"),
    output="regions, keyed by element",
)
def construct_headroom_region(model: Model, results, spaces, obstacles, height_mm) -> Result:
    sps = [(s, model.geometry(s)) for s in _ids(results, spaces)]
    sps = [(s, g) for s, g in sps if g is not None]
    if not sps:
        raise ToolError("construct_headroom_region needs spaces with geometry.")
    out, det = {}, {}
    for j in _ids(results, obstacles):
        g = model.geometry(j)
        if g is None:
            continue
        reg = None
        for s, gs in sps:
            floor = float(gs.bbox_min[2])
            if g.bbox_max[2] <= floor:
                continue
            low = _plan_below(g, floor + height_mm).difference(_plan_below(g, floor + _FLOOR_TOL).buffer(1.0)).intersection(gs.footprint)
            low = shapely.set_precision(low.buffer(-2.0, join_style=2).buffer(2.0, join_style=2), 1.0)  # drop slivers and spikes left by the triangulation
            if low.is_empty or low.area < 1.0:
                continue
            reg = low if reg is None else reg.union(low)
            det[j] = {"space": model.element(s).Name, "height_mm": height_mm, "area_m2": round(low.area / 1e6, 2)}
        if reg is not None:
            out[j] = reg
    return _regions(out, det)


@tool(
    "measure_open_edge",
    "measure",
    "Length in mm of the outline of each region that is open, i.e. where one can walk into the region: the parts of "
    "its outline farther than tolerance_mm (in plan) from every obstacle element's footprint. Where the element a "
    "region was built from stands on the floor counts as closed. 0 = the outline is closed all round; details give "
    "the open stretches.",
    {"regions": NODE, "obstacles": NODE, "tolerance_mm": {"type": "number"}},
    ["regions", "obstacles"],
    node_inputs=("regions", "obstacles"),
    output="values (mm), keyed like the regions",
)
def measure_open_edge(model: Model, results, regions, obstacles, tolerance_mm=100.0) -> Result:
    src = _get(results, regions, "regions")
    obs = [(int(j), _fp(model, j)) for j in _ids(results, obstacles)]
    vals, det = {}, {}
    for k, gj in src["regions"].items():
        if not gj:
            vals[k] = None
            continue
        reg = shape(gj)
        closers = [fp for j, fp in obs if fp is not None and not fp.is_empty and j != int(k)]
        try:
            g = model.geometry(int(k))
        except (ValueError, RuntimeError, TypeError):
            g = None
        if g is not None:
            closers.append(_plan_below(g, float(g.bbox_min[2]) + _FLOOR_TOL))
        cl = unary_union(closers).buffer(tolerance_mm) if closers else Polygon()
        edge = reg.boundary
        open_ = edge.difference(cl) if not cl.is_empty else edge
        parts = [p for p in getattr(open_, "geoms", [open_]) if not p.is_empty and p.length > 1.0]
        vals[k] = round(sum(p.length for p in parts), 1)
        det[k] = {"outline_mm": round(edge.length, 1), "open_stretches": [[round(c, 0) for xy in (p.coords[0], p.coords[-1]) for c in xy] for p in parts][:8]}
    return _values(vals, det)


@tool(
    "measure_projection",
    "measure",
    "How far obstacle elements project into each region, in mm: for every obstacle whose footprint overlaps the "
    "region and whose height overlaps the region's height band (if it has one, e.g. from construct_clear_opening), "
    "the depth it reaches into the region measured across the region from the nearer side. The value per region "
    "is the largest projection (0 = nothing projects); details list each obstacle.",
    {"regions": NODE, "obstacles": NODE},
    ["regions", "obstacles"],
    node_inputs=("regions", "obstacles"),
    output="values (mm), keyed like the regions",
)
def measure_projection(model: Model, results, regions, obstacles) -> Result:
    src = _get(results, regions, "regions")
    obs = []
    for j in _ids(results, obstacles):
        g = model.geometry(j)
        if g is not None and g.footprint is not None:
            obs.append((j, g.footprint, float(g.bbox_min[2]), float(g.bbox_max[2])))
    vals, det = {}, {}
    for k, geo in src["regions"].items():
        if not geo:
            vals[k] = None
            continue
        reg = shape(geo)
        d = src["details"].get(k, {})
        zlo, zhi = d.get("z_min_mm", float("-inf")), d.get("z_max_mm", float("inf"))
        if "axis" in d:
            ax, org, u0, u1 = np.array(d["axis"]), np.array(d["origin"]), d["u0"], d["u1"]
        else:  # across the region's shorter side
            r = reg.minimum_rotated_rectangle
            c = np.array(r.exterior.coords[:4])
            e1, e2 = c[1] - c[0], c[2] - c[1]
            ax = (e1 if np.linalg.norm(e1) < np.linalg.norm(e2) else e2)
            ax = ax / np.linalg.norm(ax)
            org = c[0]
            us = (np.array(reg.exterior.coords) - org) @ ax
            u0, u1 = float(us.min()), float(us.max())
        hits = []
        for j, fp, zb, zt in obs:
            if int(j) == int(k) or zt <= zlo or zb >= zhi:
                continue
            part = reg.intersection(fp)
            if part.is_empty or part.area < 1.0:
                continue
            us = np.array([c for gg in getattr(part, "geoms", [part]) for c in gg.exterior.coords])
            us = (us - org) @ ax
            depth = min(float(us.max()) - u0, u1 - float(us.min()))
            hits.append({"element": model.element(j).Name or str(j), "id": int(j), "projection_mm": round(max(0.0, depth), 1), "z_mm": [round(zb), round(zt)]})
        vals[k] = max((h["projection_mm"] for h in hits), default=0.0)
        det[k] = {"band_mm": [zlo, zhi], "obstacles": hits}
    return _values(vals, det)


# ============================================================================== 6. aggregate


@tool(
    "aggregate",
    "aggregate",
    "Combine values: min, max, sum or count, over all values or grouped by the related element recorded by a "
    "filter_by_relation node (group_by).",
    {"input": NODE, "op": {"type": "string", "enum": ["min", "max", "sum", "count"]}, "group_by": NODE},
    ["input", "op"],
    node_inputs=("input", "group_by"),
    output="values, keyed by group",
)
def aggregate(model: Model, results, input, op, group_by=None) -> Result:
    src = _get(results, input, "values")
    groups: dict[Any, list] = {}
    rel = _get(results, group_by, "elements").get("related", {}) if group_by else {}
    for k, v in src["values"].items():
        if v is None:
            continue
        g = rel.get(int(k), rel.get(str(k))) if group_by else "all"
        if g is None:
            continue
        groups.setdefault(g, []).append(v)
    f = {"min": min, "max": max, "sum": sum, "count": len}[op]
    return _values({g: round(float(f(v)), 3) for g, v in groups.items()}, {g: {"n": len(v)} for g, v in groups.items()}, unit=src["unit"] if op != "count" else "count")


# ============================================================================== 7. check


@tool(
    "check_values",
    "check",
    "Compare each value with the requirement, in the value's unit. Use 'between' with threshold (min) and threshold_max.",
    {
        "input": NODE,
        "operator": {"type": "string", "enum": [">=", "<=", ">", "<", "between"]},
        "threshold": {"type": "number"},
        "threshold_max": {"type": "number"},
        "requirement": {"type": "string", "description": "Short quote of the requirement, e.g. '32 in (815 mm) min'."},
    },
    ["input", "operator", "threshold", "requirement"],
    node_inputs=("input",),
    output="checks (pass/fail per element)",
)
def check_values(model: Model, results, input, operator, threshold, requirement, threshold_max=None) -> Result:
    src = _get(results, input, "values")
    out = {}
    for i, v in src["values"].items():
        if v is None:
            ok = None
        elif operator == "between":
            if threshold_max is None:
                raise ToolError("'between' needs threshold_max.")
            ok = threshold <= v <= threshold_max
        else:
            ok = _NUM_OPS[operator](v, threshold)
        out[i] = {"value": v, "pass": ok}
    return {"kind": "checks", "results": out, "requirement": requirement, "operator": operator, "threshold": threshold, "threshold_max": threshold_max, "unit": src["unit"], "viz": src.get("viz")}


@tool(
    "check_exists",
    "check",
    "Pass where the region (or value) exists: a constructed region that could be placed, or a non-empty result.",
    {"input": NODE, "requirement": {"type": "string"}},
    ["input", "requirement"],
    node_inputs=("input",),
    output="checks (pass/fail per key)",
)
def check_exists(model: Model, results, input, requirement) -> Result:
    src = _get(results, input, "regions", "values")
    items = src["regions"] if src["kind"] == "regions" else src["values"]
    def value(k, v):
        d = (src.get("details", {}).get(k) or {}).get("max_diameter_mm")
        return f"largest fit {d} mm" if d is not None else ("present" if v else "none")

    out = {k: {"value": value(k, v), "pass": bool(v)} for k, v in items.items()}
    return {"kind": "checks", "results": out, "requirement": requirement, "operator": "exists", "threshold": None, "threshold_max": None, "unit": "", "regions": src.get("regions")}


@tool(
    "combine_checks",
    "check",
    "Combine two check results per key: 'all' = pass only where both pass, 'any' = pass where at least one "
    "passes (alternative ways to comply).",
    {"a": NODE, "b": NODE, "op": {"type": "string", "enum": ["all", "any"]}, "requirement": {"type": "string"}},
    ["a", "b", "op"],
    node_inputs=("a", "b"),
    output="checks (pass/fail per key)",
)
def combine_checks(model: Model, results, a, b, op, requirement="") -> Result:
    ra, rb = _get(results, a, "checks")["results"], _get(results, b, "checks")["results"]
    out = {}
    for k in dict.fromkeys(list(ra) + list(rb)):
        pa, pb = (ra.get(k) or {}).get("pass"), (rb.get(k) or {}).get("pass")
        vals = [p for p in (pa, pb) if p is not None]
        ok = (all(vals) if op == "all" else any(vals)) if vals else None
        out[k] = {"value": f"{(ra.get(k) or {}).get('value')} | {(rb.get(k) or {}).get('value')}", "pass": ok}
    return {"kind": "checks", "results": out, "requirement": requirement, "operator": op, "threshold": None, "threshold_max": None, "unit": ""}


@tool(
    "check_region_clear",
    "check",
    "Pass where a region is not obstructed: no obstacle footprint overlaps it by more than tolerance_mm2.",
    {"regions": NODE, "obstacles": NODE, "requirement": {"type": "string"}, "tolerance_mm2": {"type": "number"}},
    ["regions", "obstacles", "requirement"],
    node_inputs=("regions", "obstacles"),
    output="checks (pass/fail per region, with the obstructing elements)",
)
def check_region_clear(model: Model, results, regions, obstacles, requirement, tolerance_mm2=100.0) -> Result:
    src = _get(results, regions, "regions")
    obs = [(i, _fp(model, i)) for i in _ids(results, obstacles)]
    out = {}
    for k, gj in src["regions"].items():
        if not gj:
            out[k] = {"value": "no region", "pass": None}
            continue
        reg = shapely.geometry.shape(gj)
        hit = [model.element(i).Name for i, fp in obs if fp is not None and int(i) != int(k) and reg.intersection(fp).area > tolerance_mm2]
        out[k] = {"value": ", ".join(hit) if hit else "clear", "pass": not hit}
    return {"kind": "checks", "results": out, "requirement": requirement, "operator": "clear", "threshold": None, "threshold_max": None, "unit": "", "regions": src["regions"]}


# ============================================================================== helpers

# Result kinds a node-input argument takes, where it is not plain "elements".
INPUT_KINDS: dict[str, dict[str, list[str]]] = {
    "measure_layer_thickness": {"input": ["elements"]},
    "filter_by_material": {"input": ["elements"]},
    "measure_distance": {"pairs": ["pairs"]},
    "measure_angle": {"pairs": ["pairs"]},
    "measure_offset": {"pairs": ["pairs"]},
    "measure_length": {"input": ["elements"]},
    "measure_openings": {"input": ["elements"]},
    "measure_area": {"input": ["elements", "regions"]},
    "construct_turning_space": {"regions": ["regions"]},
    "aggregate": {"input": ["values"], "group_by": ["elements"]},
    "check_values": {"input": ["values"]},
    "check_exists": {"input": ["regions", "values"]},
    "check_region_clear": {"regions": ["regions"], "obstacles": ["elements"]},
    "measure_projection": {"regions": ["regions"], "obstacles": ["elements"]},
    "measure_open_edge": {"regions": ["regions"], "obstacles": ["elements"]},
    "place_shape": {"regions": ["regions"], "shape": ["regions"]},
    "combine_checks": {"a": ["checks"], "b": ["checks"]},
    "filter_by_value": {"input": ["values"]},
}


def run_tool(model: Model, results: dict[str, Result], name: str, args: dict) -> Result:
    if name not in REGISTRY:
        raise ToolError(f"Unknown tool '{name}'.")
    args = {k: v for k, v in args.items() if k != "provenance"}
    try:
        return REGISTRY[name].fn(model, results, **args)
    except TypeError as e:
        raise ToolError(f"Bad arguments for {name}: {e}") from e


def summarize(model: Model, result: Result, limit: int = 25) -> str:
    """Compact text the agent reads after each call."""

    def label(i):
        try:
            el = model.element(int(i))
            return f"{el.Name or el.is_a()}#{i}"
        except (ValueError, RuntimeError):
            return str(i)

    k = result["kind"]
    if k == "elements":
        ids = result["ids"]
        more = f" (+{len(ids) - limit} more)" if len(ids) > limit else ""
        return f"{len(ids)} elements: " + ", ".join(label(i) for i in ids[:limit]) + more
    if k == "pairs":
        return f"{len(result['pairs'])} pairs: " + "; ".join(f"{label(s)} -> {label(t)}" for s, t in list(result["pairs"].items())[:limit])
    if k == "values":
        return f"{len(result['values'])} values: " + "; ".join(f"{label(i)}={v} {result['unit']}" for i, v in list(result["values"].items())[:limit])
    if k == "regions":
        rows = []
        for i, g in list(result["regions"].items())[:limit]:
            d = result["details"].get(i, {})
            rows.append(f"{label(i)}: " + ("none" if not g else f"{round(shape(g).area / 1e6, 2)} m2") + (f" {d}" if d else ""))
        return f"{len(result['regions'])} regions: " + "; ".join(rows)
    if k == "checks":
        res = result["results"]
        n_fail = sum(1 for r in res.values() if r["pass"] is False)
        rows = [f"{label(i)}: {r['value']} -> {'PASS' if r['pass'] else 'FAIL' if r['pass'] is False else 'N/A'}" for i, r in res.items()]
        return f"{len(res)} checked, {n_fail} fail. " + "; ".join(rows[:limit])
    return str(result)
