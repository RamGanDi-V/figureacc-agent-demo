"""IFC model wrapper: loads a model once and caches the geometry the tools need.

All lengths exposed by this module are in millimetres, whatever the IFC file's unit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

import os

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element
import ifcopenshell.util.unit
import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union


@dataclass
class Geometry:
    verts: np.ndarray  # (n, 3) mm, world coordinates
    faces: np.ndarray  # (m, 3) vertex indices

    @cached_property
    def bbox_min(self) -> np.ndarray:
        return self.verts.min(axis=0)

    @cached_property
    def bbox_max(self) -> np.ndarray:
        return self.verts.max(axis=0)

    @cached_property
    def footprint(self):
        """Plan projection (XY) as a shapely geometry: the union of projected triangles."""
        tris = []
        for a, b, c in self.faces:
            poly = Polygon([self.verts[a, :2], self.verts[b, :2], self.verts[c, :2]])
            if poly.area > 1e-6:
                tris.append(poly)
        return unary_union(tris).buffer(0) if tris else Polygon()

    @cached_property
    def centroid(self) -> np.ndarray:
        return (self.bbox_min + self.bbox_max) / 2


@dataclass
class Model:
    path: str
    ifc: ifcopenshell.file = field(init=False)
    _geom: dict[int, Geometry | None] = field(default_factory=dict, init=False)

    def __post_init__(self):
        self.ifc = ifcopenshell.open(self.path)
        self._settings = ifcopenshell.geom.settings()
        self._settings.set("use-world-coords", True)
        # geometry comes back in metres; property values are in the file's length unit
        self.length_to_mm = ifcopenshell.util.unit.calculate_unit_scale(self.ifc) * 1000.0

    def element(self, step_id: int):
        return self.ifc.by_id(step_id)

    def geometry(self, step_id: int) -> Geometry | None:
        if step_id not in self._geom:
            el = self.ifc.by_id(step_id)
            geo = None
            if getattr(el, "Representation", None) is not None:
                try:
                    shape = ifcopenshell.geom.create_shape(self._settings, el)
                    verts = np.array(shape.geometry.verts, dtype=float).reshape(-1, 3) * 1000.0
                    faces = np.array(shape.geometry.faces, dtype=int).reshape(-1, 3)
                    if len(verts):
                        geo = Geometry(verts, faces)
                except RuntimeError:
                    geo = None
            self._geom[step_id] = geo
        return self._geom[step_id]

    def describe(self, step_id: int) -> dict:
        el = self.ifc.by_id(step_id)
        return {
            "id": step_id,
            "guid": el.GlobalId,
            "class": el.is_a(),
            "name": el.Name,
            "predefined_type": ifcopenshell.util.element.get_predefined_type(el),
        }

    def material_layers(self, step_id: int) -> list[dict]:
        """Material layers of an element (occurrence or inherited from its type), top/outer first as stored:
        [{material, name, category, thickness_mm}]. Empty when the element has no layer set."""
        mat = ifcopenshell.util.element.get_material(self.ifc.by_id(step_id), should_inherit=True)
        if mat is None:
            return []
        if mat.is_a("IfcMaterialLayerSetUsage"):
            mat = mat.ForLayerSet
        if not mat.is_a("IfcMaterialLayerSet"):
            return []
        return [{"material": getattr(l.Material, "Name", None) or "", "name": getattr(l, "Name", None) or "",
                 "category": getattr(l, "Category", None) or "", "thickness_mm": round(float(l.LayerThickness) * self.length_to_mm, 2)}
                for l in mat.MaterialLayers]

    def material_names(self, step_id: int) -> list[str]:
        """Every material name attached to an element (single material, layers, constituents, profiles, lists)."""
        mat = ifcopenshell.util.element.get_material(self.ifc.by_id(step_id), should_inherit=True)
        if mat is None:
            return []
        names = [getattr(mat, "Name", None)]
        for m in ifcopenshell.util.element.get_materials(self.ifc.by_id(step_id), should_inherit=True) or []:
            names.append(m.Name)
        return [n for n in dict.fromkeys(names) if n]

    def summary(self) -> dict:
        """Short inventory the agent sees before planning: class counts and a few names."""
        out: dict[str, dict] = {}
        for el in self.ifc.by_type("IfcProduct"):
            if el.is_a("IfcOpeningElement") or el.is_a("IfcSpatialStructureElement") and not el.is_a("IfcSpace"):
                continue
            entry = out.setdefault(el.is_a(), {"count": 0, "examples": [], "predefined_types": set()})
            entry["count"] += 1
            if len(entry["examples"]) < 6:
                entry["examples"].append(el.Name)
            pt = ifcopenshell.util.element.get_predefined_type(el)
            if pt:
                entry["predefined_types"].add(pt)
        for v in out.values():
            v["predefined_types"] = sorted(v["predefined_types"])
        return out

    def tessellate_all(self, progress=None) -> None:
        """Fill the geometry cache for every product in one multi-threaded pass.

        Per-element create_shape is single-threaded and repeats set-up work, which makes large
        files slow; the iterator shares it and uses all cores. Falls back silently per element."""
        products = [el for el in self.ifc.by_type("IfcProduct") if not el.is_a("IfcOpeningElement")]
        todo = {el.id() for el in products if el.id() not in self._geom and getattr(el, "Representation", None) is not None}
        if not todo:
            return
        try:
            it = ifcopenshell.geom.iterator(self._settings, self.ifc, os.cpu_count() or 1,
                                            include=[self.ifc.by_id(i) for i in todo])
        except Exception:
            return
        if not it.initialize():
            return
        done = 0
        while True:
            shape = it.get()
            verts = np.array(shape.geometry.verts, dtype=float).reshape(-1, 3) * 1000.0
            faces = np.array(shape.geometry.faces, dtype=int).reshape(-1, 3)
            self._geom[shape.id] = Geometry(verts, faces) if len(verts) else None
            done += 1
            if progress:
                progress(done, len(todo))
            if not it.next():
                break

    def mesh_payload(self, progress=None) -> list[dict]:
        """Triangle meshes for the HTML viewer. progress(done, total) is called per element."""
        self.tessellate_all(progress)
        items = []
        products = self.ifc.by_type("IfcProduct")
        for el in products:
            if el.is_a("IfcOpeningElement"):
                continue
            geo = self.geometry(el.id())
            if geo is None:
                continue
            items.append(
                {
                    **self.describe(el.id()),
                    "verts": np.round(geo.verts, 1).flatten().tolist(),
                    "faces": geo.faces.flatten().tolist(),
                }
            )
        return items
