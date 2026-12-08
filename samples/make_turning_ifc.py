"""Build a small IFC4 model for ADA 304.3.2 (T-shaped turning space).

Five rooms (IfcSpace, walls around them), some with cabinets (IfcFurniture). Figure 304.3.2: the T lies
in a 1525 x 1525 square; the arms are a full-width band 915 deep; the base is 915 wide, centred, and
runs 610 below the arms (so each arm overhangs the base by 305).

    room  plan                                                   T fits | 1525 square | T plus 305 / 610 clearances
    R-1   1600 x 1600, empty                                     pass   | fits        | does not fit
    R-2   1600 x 1600, cabinets 300 x 600 in both lower corners  pass   | no  (trap)  | no
    R-3   1600 x 950 with a 1000 x 500 alcove (base < 610)       FAIL   | no          | no
    R-4   corridor 1450 x 3000                                   FAIL   | no          | no
    R-5   corridor 950 x 3000 with a 950 wide, 700 long branch   pass   | no  (trap)  | no   (T fits rotated)

Run:  python samples/make_turning_ifc.py samples/ada_turning.ifc
"""

from __future__ import annotations

import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.geometry
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.unit
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_sample_ifc import body, place, rect_solid  # noqa: E402

H = 2700.0
WALL_T = 100.0

ROOMS = [
    ("R-1", "Room 1", box(0, 0, 1600, 1600), []),
    ("R-2", "Room 2", box(0, 0, 1600, 1600), [(0, 0, 300, 600), (1300, 0, 1600, 600)]),
    ("R-3", "Room 3", unary_union([box(0, 500, 1600, 1450), box(300, 0, 1300, 500)]), []),
    ("R-4", "Corridor 4", box(0, 0, 1450, 3000), []),
    ("R-5", "Corridor 5", unary_union([box(0, 0, 950, 3000), box(950, 1025, 1650, 1975)]), []),
]
GAP = 800.0


def _poly(f, ring):
    pts = [f.createIfcCartesianPoint((float(x), float(y))) for x, y in ring]
    return f.createIfcPolyline(pts)


def solid(f, poly: Polygon, z0, h):
    outer = _poly(f, list(poly.exterior.coords))
    if poly.interiors:
        prof = f.createIfcArbitraryProfileDefWithVoids("AREA", None, outer, [_poly(f, list(r.coords)) for r in poly.interiors])
    else:
        prof = f.createIfcArbitraryClosedProfileDef("AREA", None, outer)
    pos = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, z0)))
    return f.createIfcExtrudedAreaSolid(prof, pos, f.createIfcDirection((0.0, 0.0, 1.0)), h)


def build(path: str) -> None:
    f = ifcopenshell.file(schema="IFC4")
    project = ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name="FigureACC ADA turning space")
    units = [ifcopenshell.api.unit.add_si_unit(f, unit_type="LENGTHUNIT", prefix="MILLI"), ifcopenshell.api.unit.add_si_unit(f, unit_type="AREAUNIT"),
             ifcopenshell.api.unit.add_si_unit(f, unit_type="PLANEANGLEUNIT")]
    ifcopenshell.api.unit.assign_unit(f, units=units)
    model_ctx = ifcopenshell.api.context.add_context(f, context_type="Model")
    ctx = ifcopenshell.api.context.add_context(f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model_ctx)
    site = ifcopenshell.api.root.create_entity(f, ifc_class="IfcSite", name="Site")
    bldg = ifcopenshell.api.root.create_entity(f, ifc_class="IfcBuilding", name="Building")
    storey = ifcopenshell.api.root.create_entity(f, ifc_class="IfcBuildingStorey", name="Ground floor")
    ifcopenshell.api.aggregate.assign_object(f, products=[site], relating_object=project)
    ifcopenshell.api.aggregate.assign_object(f, products=[bldg], relating_object=site)
    ifcopenshell.api.aggregate.assign_object(f, products=[storey], relating_object=bldg)
    for p in (site, bldg, storey):
        place(f, p)

    def element(cls, name, solids, predefined=None, **attrs):
        e = ifcopenshell.api.root.create_entity(f, ifc_class=cls, name=name, predefined_type=predefined)
        for k, v in attrs.items():
            setattr(e, k, v)
        place(f, e)
        ifcopenshell.api.geometry.assign_representation(f, product=e, representation=body(f, ctx, solids))
        ifcopenshell.api.spatial.assign_container(f, products=[e], relating_structure=storey)
        return e

    x = 0.0
    for name, long_name, poly, cabinets in ROOMS:
        from shapely.affinity import translate

        pl = translate(poly, x, 0)
        sp = ifcopenshell.api.root.create_entity(f, ifc_class="IfcSpace", name=name, predefined_type="INTERNAL")
        sp.LongName = long_name
        place(f, sp)
        ifcopenshell.api.geometry.assign_representation(f, product=sp, representation=body(f, ctx, [solid(f, pl, 0.0, H)]))
        ifcopenshell.api.aggregate.assign_object(f, products=[sp], relating_object=storey)
        wall = pl.buffer(WALL_T, join_style=2).difference(pl)
        element("IfcWall", f"W-{name}", [solid(f, wall, 0.0, H)], predefined="SOLIDWALL")
        for k, (a, b, c, d) in enumerate(cabinets):
            element("IfcFurniture", f"CB-{name[2:]}{chr(97 + k)}", [rect_solid(f, x + a, b, x + c, d, 0, 900)], predefined="USERDEFINED", ObjectType="Base cabinet")
        x += pl.bounds[2] - pl.bounds[0] + GAP + 2 * WALL_T
    f.write(path)
    print(f"wrote {path}: {len(f.by_type('IfcProduct'))} products")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "samples/ada_turning.ifc")
