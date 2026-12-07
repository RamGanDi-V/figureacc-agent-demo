"""Atomic BIM tools the agent composes.

Each tool is a pure function of (model, earlier node results, arguments). Tools refer to
earlier results by node id ("n1", "n2", ...), so a finished run is a small dataflow graph.
That graph, saved as JSON, is the computer-processable form of the clause: it can be
re-executed on another IFC model without the language model (see graph.py).

Three kinds of results flow between nodes:
  elements  {"kind": "elements", "ids": [...]}
  values    {"kind": "values", "unit": "mm", "values": {id: float|None}, "details": {id: {...}}}
  checks    {"kind": "checks", "results": {id: {"value": float|None, "pass": bool|None}}}
"""

from __future__ import annotations

import operator as op
import re
from dataclasses import dataclass
from typing import Any, Callable

import ifcopenshell.util.element as uel
import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from .model import Model

Result = dict[str, Any]


class ToolError(Exception):
    """Raised for bad arguments; the message goes back to the agent so it can retry."""


@dataclass
class Tool:
    name: str
    stage: str  # select | filter | compute | check
    description: str
    parameters: dict  # JSON schema for the arguments
    fn: Callable[..., Result]
    node_inputs: tuple[str, ...] = ()  # argument names that reference earlier nodes

    def schema(self) -> dict:
        return {"name": self.name, "description": f"[{self.stage}] {self.description}", "input_schema": self.parameters}


REGISTRY: dict[str, Tool] = {}


def tool(name, stage, description, properties, required, node_inputs=()):
    def deco(fn):
        REGISTRY[name] = Tool(
            name=name,
            stage=stage,
            description=description,
            parameters={"type": "object", "properties": properties, "required": required, "additionalProperties": False},
            fn=fn,
            node_inputs=tuple(node_inputs),
        )
        return fn

    return deco


NODE = {"type": "string", "description": "Id of an earlier node, e.g. 'n1'."}


def _get(results: dict[str, Result], node_id: str, kind: str) -> Result:
    if node_id not in results:
        raise ToolError(f"Unknown node '{node_id}'. Existing nodes: {sorted(results)}")
    r = results[node_id]
    if r["kind"] != kind:
        raise ToolError(f"Node '{node_id}' holds {r['kind']}, but this argument needs {kind}.")
    return r


def _elements(ids) -> Result:
    return {"kind": "elements", "ids": sorted(set(ids))}


# ----------------------------------------------------------------------------- select


@tool(
    "select_by_class",
    "select",
    "Select every element of an IFC class (subclasses included), e.g. IfcDoor, IfcWall, IfcSpace, IfcSanitaryTerminal.",
    {"ifc_class": {"type": "string"}},
    ["ifc_class"],
)
def select_by_class(model: Model, results, ifc_class: str) -> Result:
    try:
        els = model.ifc.by_type(ifc_class)
    except RuntimeError as e:
        raise ToolError(f"'{ifc_class}' is not an IFC class in schema {model.ifc.schema}.") from e
    return _elements(e.id() for e in els)


# ----------------------------------------------------------------------------- filter

_STR_OPS = {
    "equals": lambda a, b: str(a).lower() == str(b).lower(),
    "contains": lambda a, b: str(b).lower() in str(a).lower(),
    "regex": lambda a, b: re.search(str(b), str(a), re.I) is not None,
}
_NUM_OPS = {">": op.gt, ">=": op.ge, "<": op.lt, "<=": op.le}


def _match(value, operator_name: str, target) -> bool:
    if value is None:
        return False
    if operator_name in _STR_OPS:
        return _STR_OPS[operator_name](value, target)
    if operator_name in _NUM_OPS:
        try:
            return _NUM_OPS[operator_name](float(value), float(target))
        except (TypeError, ValueError):
            return False
    raise ToolError(f"Unknown operator '{operator_name}'.")


OPERATORS = {"type": "string", "enum": [*_STR_OPS, *_NUM_OPS]}


@tool(
    "filter_by_attribute",
    "filter",
    "Keep elements whose IFC attribute matches. attribute is one of Name, LongName, ObjectType, Description, PredefinedType.",
    {
        "input": NODE,
        "attribute": {"type": "string", "enum": ["Name", "LongName", "ObjectType", "Description", "PredefinedType"]},
        "operator": OPERATORS,
        "value": {"type": "string"},
    },
    ["input", "attribute", "operator", "value"],
    node_inputs=("input",),
)
def filter_by_attribute(model: Model, results, input: str, attribute: str, operator: str, value: str) -> Result:
    keep = []
    for i in _get(results, input, "elements")["ids"]:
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
)
def filter_by_property(model: Model, results, input, pset, property, operator, value) -> Result:
    keep = []
    for i in _get(results, input, "elements")["ids"]:
        v = uel.get_pset(model.element(i), pset, property)
        if _match(v, operator, value):
            keep.append(i)
    return _elements(keep)


@tool(
    "filter_located_in",
    "filter",
    "Keep elements whose plan centre lies inside any element of a container set (usually spaces). "
    "Records which container each kept element is in.",
    {"input": NODE, "containers": NODE},
    ["input", "containers"],
    node_inputs=("input", "containers"),
)
def filter_located_in(model: Model, results, input, containers) -> Result:
    boxes = []
    for c in _get(results, containers, "elements")["ids"]:
        g = model.geometry(c)
        if g is not None:
            boxes.append((c, g.footprint.buffer(1.0)))
    keep, where = [], {}
    for i in _get(results, input, "elements")["ids"]:
        g = model.geometry(i)
        if g is None:
            continue
        p = Point(g.centroid[:2])
        for c, fp in boxes:
            if fp.contains(p):
                keep.append(i)
                where[i] = c
                break
    out = _elements(keep)
    out["container_of"] = where
    return out


# ----------------------------------------------------------------------------- compute


def _values(values: dict, details: dict, unit="mm", **extra) -> Result:
    return {"kind": "values", "unit": unit, "values": values, "details": details, **extra}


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


@tool(
    "compute_door_clear_width",
    "compute",
    "Clear opening width of each door in mm. measured_between chooses the reference faces: "
    "'lining_faces' = between the two door frame (lining) faces, ignoring the leaf; "
    "'door_face_and_stop' = from the face of the leaf opened 90 degrees to the opposite stop, "
    "so the leaf thickness is subtracted as well.",
    {"input": NODE, "measured_between": {"type": "string", "enum": ["lining_faces", "door_face_and_stop"]}},
    ["input", "measured_between"],
    node_inputs=("input",),
)
def compute_door_clear_width(model: Model, results, input, measured_between) -> Result:
    vals, det = {}, {}
    s = model.length_to_mm
    for i in _get(results, input, "elements")["ids"]:
        d = model.element(i)
        if not d.is_a("IfcDoor"):
            raise ToolError(f"Element {i} ({d.is_a()}) is not a door.")
        lining, panel = _door_props(d)
        if d.OverallWidth is None:
            vals[i], det[i] = None, {"note": "OverallWidth missing"}
            continue
        overall = d.OverallWidth * s
        lining_t = (lining.LiningThickness or 0) * s if lining else 0.0
        leaf_t = (panel.PanelDepth or 0) * s if panel else 0.0
        clear = overall - 2 * lining_t - (leaf_t if measured_between == "door_face_and_stop" else 0.0)
        vals[i] = round(clear, 1)
        det[i] = {"overall_width": overall, "lining_thickness": lining_t, "leaf_thickness": leaf_t, "measured_between": measured_between}
    return _values(vals, det)


@tool(
    "compute_turning_circle",
    "compute",
    "Diameter (mm) of the largest circle that fits in the plan of each space, after removing the plan footprints "
    "of obstacle elements (optional). Use it for turning-space requirements.",
    {"spaces": NODE, "obstacles": NODE},
    ["spaces"],
    node_inputs=("spaces", "obstacles"),
)
def compute_turning_circle(model: Model, results, spaces, obstacles=None) -> Result:
    obs = []
    if obstacles:
        for i in _get(results, obstacles, "elements")["ids"]:
            g = model.geometry(i)
            if g is not None:
                obs.append(g.footprint)
    obs_union = unary_union(obs) if obs else None
    vals, det, viz = {}, {}, {}
    for i in _get(results, spaces, "elements")["ids"]:
        g = model.geometry(i)
        if g is None:
            vals[i] = None
            continue
        free = g.footprint
        if obs_union is not None:
            free = free.difference(obs_union)
        if free.is_empty:
            vals[i] = 0.0
            continue
        import shapely

        mic = shapely.maximum_inscribed_circle(free, tolerance=1.0)
        centre = np.array(mic.coords[0])
        radius = float(np.linalg.norm(np.array(mic.coords[1]) - centre))
        vals[i] = round(2 * radius, 1)
        det[i] = {"free_area_m2": round(free.area / 1e6, 2), "obstacle_count": len(obs)}
        viz[i] = {"circle": [round(centre[0], 1), round(centre[1], 1), round(radius, 1)]}
    return _values(vals, det, viz=viz)


_DIRS = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}


@tool(
    "compute_wall_distances",
    "compute",
    "For each source element, cast plan rays from its centre in +x/-x/+y/-y and measure the distance (mm) to the "
    "first target face (e.g. walls). 'rear' is the nearest hit (the wall the element backs onto); 'side' is the "
    "nearest hit perpendicular to the rear direction. report picks which distance becomes the value.",
    {"sources": NODE, "targets": NODE, "report": {"type": "string", "enum": ["side", "rear", "min", *_DIRS]}},
    ["sources", "targets", "report"],
    node_inputs=("sources", "targets"),
)
def compute_wall_distances(model: Model, results, sources, targets, report) -> Result:
    tgt = [model.geometry(i) for i in _get(results, targets, "elements")["ids"]]
    tgt_union = unary_union([g.footprint for g in tgt if g is not None])
    if tgt_union.is_empty:
        raise ToolError("Target set has no geometry.")
    vals, det, viz = {}, {}, {}
    for i in _get(results, sources, "elements")["ids"]:
        g = model.geometry(i)
        if g is None:
            vals[i] = None
            continue
        c = g.centroid[:2]
        hits = {}
        for k, (dx, dy) in _DIRS.items():
            ray = LineString([c, (c[0] + dx * 50000, c[1] + dy * 50000)])
            inter = ray.intersection(tgt_union)
            if not inter.is_empty:
                hits[k] = round(Point(c).distance(inter), 1)
        if not hits:
            vals[i] = None
            continue
        rear = min(hits, key=hits.get)
        perp = ["+y", "-y"] if rear in ("+x", "-x") else ["+x", "-x"]
        side_hits = {k: hits[k] for k in perp if k in hits}
        side = min(side_hits, key=side_hits.get) if side_hits else None
        pick = {"rear": rear, "side": side, "min": rear}.get(report, report)
        vals[i] = hits.get(pick) if pick else None
        det[i] = {"hits": hits, "rear_direction": rear, "side_direction": side}
        if pick in hits:
            dx, dy = _DIRS[pick]
            viz[i] = {"line": [round(c[0], 1), round(c[1], 1), round(c[0] + dx * hits[pick], 1), round(c[1] + dy * hits[pick], 1)]}
    return _values(vals, det, viz=viz)


@tool(
    "compute_dimension",
    "compute",
    "Bounding-box dimension of each element in mm: size_x, size_y, height, plan_min (shorter plan side) or plan_max.",
    {"input": NODE, "dimension": {"type": "string", "enum": ["size_x", "size_y", "height", "plan_min", "plan_max"]}},
    ["input", "dimension"],
    node_inputs=("input",),
)
def compute_dimension(model: Model, results, input, dimension) -> Result:
    vals, det = {}, {}
    for i in _get(results, input, "elements")["ids"]:
        g = model.geometry(i)
        if g is None:
            vals[i] = None
            continue
        sx, sy, sz = g.bbox_max - g.bbox_min
        v = {"size_x": sx, "size_y": sy, "height": sz, "plan_min": min(sx, sy), "plan_max": max(sx, sy)}[dimension]
        vals[i] = round(float(v), 1)
        det[i] = {"size_x": round(float(sx), 1), "size_y": round(float(sy), 1), "height": round(float(sz), 1)}
    return _values(vals, det)


# ----------------------------------------------------------------------------- check


@tool(
    "check_values",
    "check",
    "Compare each value of a compute node with the requirement. Thresholds are in the compute node's unit (mm). "
    "Use 'between' with threshold (min) and threshold_max (max) for ranges.",
    {
        "input": NODE,
        "operator": {"type": "string", "enum": [">=", "<=", ">", "<", "between"]},
        "threshold": {"type": "number"},
        "threshold_max": {"type": "number"},
        "requirement": {"type": "string", "description": "Short quote of the requirement, e.g. '32 in (815 mm) min'."},
    },
    ["input", "operator", "threshold", "requirement"],
    node_inputs=("input",),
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
    return {
        "kind": "checks",
        "results": out,
        "requirement": requirement,
        "operator": operator,
        "threshold": threshold,
        "threshold_max": threshold_max,
        "unit": src["unit"],
    }


# ----------------------------------------------------------------------------- helpers


def run_tool(model: Model, results: dict[str, Result], name: str, args: dict) -> Result:
    if name not in REGISTRY:
        raise ToolError(f"Unknown tool '{name}'.")
    try:
        return REGISTRY[name].fn(model, results, **args)
    except TypeError as e:
        raise ToolError(f"Bad arguments for {name}: {e}") from e


def summarize(model: Model, result: Result, limit: int = 25) -> str:
    """Compact text the agent reads after each call."""

    def label(i):
        el = model.element(int(i))
        return f"{el.Name or el.is_a()}#{i}"

    if result["kind"] == "elements":
        ids = result["ids"]
        names = ", ".join(label(i) for i in ids[:limit])
        more = f" (+{len(ids) - limit} more)" if len(ids) > limit else ""
        return f"{len(ids)} elements: {names}{more}"
    if result["kind"] == "values":
        rows = [f"{label(i)}={v} {result['unit']}" for i, v in list(result["values"].items())[:limit]]
        return f"{len(result['values'])} values: " + "; ".join(rows)
    if result["kind"] == "checks":
        res = result["results"]
        n_fail = sum(1 for r in res.values() if r["pass"] is False)
        rows = [f"{label(i)}: {r['value']} -> {'PASS' if r['pass'] else 'FAIL' if r['pass'] is False else 'N/A'}" for i, r in res.items()]
        return f"{len(res)} checked, {n_fail} fail. " + "; ".join(rows[:limit])
    return str(result)
