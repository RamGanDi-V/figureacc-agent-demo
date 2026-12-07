"""Read-only IFC inspection for the model viewer: spatial tree and element properties."""

from __future__ import annotations

import ifcopenshell.util.element as uel

from .model import Model


def _plain(v):
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    if hasattr(v, "is_a"):
        name = getattr(v, "Name", None) if v.is_entity() else None
        return f"#{v.id()} {v.is_a()}" + (f" '{name}'" if name else "") if v.id() else str(v.wrappedValue if hasattr(v, "wrappedValue") else v)
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v][:20]
    return str(v)


def attributes(el) -> dict:
    info = el.get_info(recursive=False)
    skip = {"id", "type", "OwnerHistory", "Representation", "ObjectPlacement"}
    return {k: _plain(v) for k, v in info.items() if k not in skip and v is not None}


def _psets(el, **kw) -> dict:
    out = {}
    for name, props in uel.get_psets(el, **kw).items():
        out[name] = {k: _plain(v) for k, v in props.items() if k != "id"}
    return out


def _other_property_defs(obj) -> dict:
    """IfcDoorLiningProperties and other non-pset property definitions (common on door/window types)."""
    out = {}
    for d in list(getattr(obj, "HasPropertySets", None) or []):
        if not d.is_a("IfcPropertySet") and not d.is_a("IfcElementQuantity"):
            out[d.Name or d.is_a()] = {k: v for k, v in attributes(d).items() if k not in ("GlobalId", "Name")}
    return out


def element_properties(model: Model, step_id: int) -> dict:
    el = model.element(step_id)
    typ = uel.get_type(el)
    cont = uel.get_container(el)
    agg = uel.get_aggregate(el)
    mat = uel.get_material(el)
    g = model.geometry(step_id)
    rel = {}
    if cont is not None:
        rel["Contained in"] = _plain(cont)
    if agg is not None:
        rel["Part of"] = _plain(agg)
    parts = uel.get_decomposition(el) if hasattr(uel, "get_decomposition") else []
    if parts:
        rel["Decomposes into"] = [_plain(p) for p in parts][:30]
    for attr, label in (("FillsVoids", "Fills opening in"), ("HasOpenings", "Has openings"), ("ConnectedTo", "Connected to"), ("ConnectedFrom", "Connected from")):
        for r in getattr(el, attr, None) or []:
            for k in ("RelatingBuildingElement", "RelatedOpeningElement", "RelatedElement", "RelatingElement"):
                tgt = getattr(r, k, None)
                if tgt is not None and tgt != el:
                    rel.setdefault(label, []).append(_plain(tgt))
    if mat is not None:
        rel["Material"] = _plain(mat)
    geo = None
    if g is not None:
        geo = {
            "bbox_min_mm": [round(float(x), 1) for x in g.bbox_min],
            "bbox_max_mm": [round(float(x), 1) for x in g.bbox_max],
            "size_mm": [round(float(x), 1) for x in g.bbox_max - g.bbox_min],
            "plan_area_m2": round(g.footprint.area / 1e6, 3),
        }
    return {
        **model.describe(step_id),
        "attributes": attributes(el),
        "type": {"name": typ.Name, "class": typ.is_a(), "attributes": attributes(typ), "psets": _psets(typ, psets_only=True)} if typ else None,
        "psets": _psets(el, psets_only=True, should_inherit=False),
        "qsets": _psets(el, qtos_only=True, should_inherit=False),
        "relations": rel,
        "geometry": geo,
        "material_layers": model.material_layers(step_id),
        "materials": model.material_names(step_id),
    }


def spatial_tree(model: Model) -> dict:
    def node(obj):
        children = []
        for r in getattr(obj, "IsDecomposedBy", None) or []:
            children += [node(c) for c in r.RelatedObjects]
        groups: dict[str, list] = {}
        for r in getattr(obj, "ContainsElements", None) or []:
            for e in r.RelatedElements:
                groups.setdefault(e.is_a(), []).append({"id": e.id(), "name": e.Name or e.is_a(), "class": e.is_a()})
        for cls, items in sorted(groups.items()):
            children.append({"group": cls, "children": sorted(items, key=lambda x: str(x["name"]))})
        return {"id": obj.id(), "name": getattr(obj, "Name", None) or obj.is_a(), "class": obj.is_a(), "children": children}

    projects = model.ifc.by_type("IfcProject")
    return node(projects[0]) if projects else {"name": "no project", "children": []}
