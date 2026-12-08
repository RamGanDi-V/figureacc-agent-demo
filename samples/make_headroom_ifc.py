"""Build two small IFC4 models for ADA 307.4 (vertical clearance).

ada_headroom_stairs.ifc  (AR2 barrier where clearance < 2030, AR3 leading edge <= 685)
    A stair hall with five open-riser-free straight stairs S-1..S-5 against the north wall, each open
    underneath. Below each stair the clearance (floor to the stair's underside) rises from 0 at the
    foot to 2030 at 3760 mm from the foot. A guardrail (IfcRailing GUARDRAIL: 50 mm posts and a
    50 mm top rail) runs along the open (south) side and returns to the wall across the end.

        stair  guardrail                         top of rail | AR2 barrier   AR3 <= 685 (top of rail)
        S-1    GR-1 to the 2030 line              680        | pass          pass
        S-2    GR-2 ends 600 short of the line    680        | FAIL          pass
        S-3    GR-3 to the 2030 line              900        | pass          FAIL
        S-4    GR-4 to the 2030 line              710        | pass          FAIL   (rail underside 660)
        S-5    none                                -         | FAIL          (no barrier)

    Figure 307.4 dimensions the 27 max (685) to the top of the guardrail's upper rail. Measured to the
    barrier's lowest point (its posts stand on the floor) every barrier would pass AR3 (GR-3, GR-4 flip).

ada_headroom_overhead.ifc  (AR1 vertical clearance >= 2030; door closers and stops >= 1980)
    A corridor with objects overhead; underside above the floor:

        D-1   duct (IfcDuctSegment)                 2100  pass
        B-2   beam (IfcBeam)                        1950  FAIL
        DC-3  door closer (IfcDiscreteAccessory)    1990  pass (exception: closers 1980 min)
        SG-4  hanging sign (proxy)                  2000  FAIL (not a closer or stop)

Run:  python samples/make_headroom_ifc.py samples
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_sample_ifc import body, place, rect_solid  # noqa: E402

WALL_T = 100.0
H = 3000.0


def _setup(name: str):
    f = ifcopenshell.file(schema="IFC4")
    project = ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name=name)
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

    def space(name, long_name, x0, y0, x1, y1, h):
        sp = ifcopenshell.api.root.create_entity(f, ifc_class="IfcSpace", name=name, predefined_type="INTERNAL")
        sp.LongName = long_name
        place(f, sp)
        ifcopenshell.api.geometry.assign_representation(f, product=sp, representation=body(f, ctx, [rect_solid(f, x0, y0, x1, y1, 0, h)]))
        ifcopenshell.api.aggregate.assign_object(f, products=[sp], relating_object=storey)
        return sp

    return f, element, space


# ----------------------------------------------------------------------------- stairs

N_RISERS, GOING, LANDING, WIDTH = 17, 280.0, 600.0, 1200.0
RISER = H / N_RISERS
UNDER_START = GOING  # the underside leaves the floor at the front of the first step
UNDER_END = ((N_RISERS - 1) * GOING + LANDING, H - 200.0)
SLOPE = UNDER_END[1] / (UNDER_END[0] - UNDER_START)
X2030 = UNDER_START + 2030.0 / SLOPE  # from the stair foot
PITCH = 6500.0
POST, RAIL = 50.0, 50.0

# stair, guardrail, top of rail, rail end measured from the 2030 line (None = no guardrail)
STAIRS = [("S-1", "GR-1", 680.0, 0.0), ("S-2", "GR-2", 680.0, -600.0), ("S-3", "GR-3", 900.0, 0.0), ("S-4", "GR-4", 710.0, 0.0), ("S-5", None, None, None)]


def stair_solid(f, x0, y_north):
    pts = [(0.0, 0.0)]
    for k in range(N_RISERS):
        pts += [((k) * GOING, (k + 1) * RISER), ((k + 1) * GOING if k < N_RISERS - 1 else (k) * GOING + LANDING, (k + 1) * RISER)]
    pts += [UNDER_END, (UNDER_START, 0.0)]
    clean = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - clean[-1][0]) > 1e-6 or abs(p[1] - clean[-1][1]) > 1e-6:
            clean.append(p)
    poly = f.createIfcPolyline([f.createIfcCartesianPoint((float(x), float(y))) for x, y in clean + [clean[0]]])
    prof = f.createIfcArbitraryClosedProfileDef("AREA", None, poly)
    pos = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((x0, y_north, 0.0)), f.createIfcDirection((0.0, -1.0, 0.0)), f.createIfcDirection((1.0, 0.0, 0.0)))
    return f.createIfcExtrudedAreaSolid(prof, pos, f.createIfcDirection((0.0, 0.0, 1.0)), WIDTH)


def guardrail(f, x0, x1, y_rail, y_wall, top):
    """Posts and a top rail along x (at y_rail .. y_rail + 50) from x0 to x1, and a return to the wall at x1."""
    z_rail = top - RAIL
    sols = [rect_solid(f, x0, y_rail, x1 + POST, y_rail + POST, z_rail, RAIL),  # rail along the stair
            rect_solid(f, x1, y_rail, x1 + POST, y_wall, z_rail, RAIL)]  # return to the wall
    n = max(1, round((x1 - x0) / 1000.0))
    for k in range(n + 1):
        x = x0 + (x1 - x0) * k / n
        sols.append(rect_solid(f, x, y_rail, x + POST, y_rail + POST, 0.0, z_rail))
    sols.append(rect_solid(f, x1, y_wall - POST - 1.0, x1 + POST, y_wall - 1.0, 0.0, z_rail))  # post at the wall
    return sols


def build_stairs(path: str) -> None:
    f, element, space = _setup("FigureACC ADA headroom (stairs)")
    n = len(STAIRS)
    length = n * PITCH
    y_n = 3000.0  # interior face of the north wall; hall from y = 0 to 3000
    element("IfcWall", "W-North", [rect_solid(f, -WALL_T, y_n, length + WALL_T, y_n + WALL_T, 0, H + 200)], predefined="SOLIDWALL")
    element("IfcWall", "W-South", [rect_solid(f, -WALL_T, -WALL_T, length + WALL_T, 0.0, 0, H + 200)], predefined="SOLIDWALL")
    element("IfcWall", "W-West", [rect_solid(f, -WALL_T, 0.0, 0.0, y_n, 0, H + 200)], predefined="SOLIDWALL")
    element("IfcWall", "W-East", [rect_solid(f, length, 0.0, length + WALL_T, y_n, 0, H + 200)], predefined="SOLIDWALL")
    space("Hall", "Stair hall", 0.0, 0.0, length, y_n, H + 200)
    for k, (sname, gname, top, short) in enumerate(STAIRS):
        x0 = 500.0 + k * PITCH
        element("IfcStair", sname, [stair_solid(f, x0, y_n)], predefined="STRAIGHT_RUN_STAIR")
        if gname:
            y_s = y_n - WIDTH
            element("IfcRailing", gname, guardrail(f, x0, x0 + X2030 + short + 10.0, y_s - 10.0 - POST, y_n, top), predefined="GUARDRAIL")
    f.write(path)
    print(f"wrote {path}: {len(f.by_type('IfcProduct'))} products; 2030 line {X2030:.0f} mm from the stair foot")


# ----------------------------------------------------------------------------- overhead


def build_overhead(path: str) -> None:
    f, element, space = _setup("FigureACC ADA headroom (overhead)")
    L, W = 12000.0, 2000.0
    element("IfcWall", "W-North", [rect_solid(f, -WALL_T, W, L + WALL_T, W + WALL_T, 0, H)], predefined="SOLIDWALL")
    element("IfcWall", "W-South", [rect_solid(f, -WALL_T, -WALL_T, L + WALL_T, 0.0, 0, H)], predefined="SOLIDWALL")
    space("C-1", "Corridor", 0.0, 0.0, L, W, H)
    element("IfcDuctSegment", "D-1", [rect_solid(f, 1000, 700, 11000, 1300, 2100, 300)], predefined="RIGIDSEGMENT")
    element("IfcBeam", "B-2", [rect_solid(f, 3000, -WALL_T, 3300, W + WALL_T, 1950, 450)], predefined="BEAM")
    element("IfcDoor", "DR-1", [rect_solid(f, 6000, -WALL_T, 6900, 0.0, 0, 2100)], predefined="DOOR", OverallWidth=900.0, OverallHeight=2100.0)
    element("IfcDiscreteAccessory", "DC-3", [rect_solid(f, 6100, 0.0, 6500, 60.0, 1990, 60)], predefined="USERDEFINED", ObjectType="Door closer")
    element("IfcBuildingElementProxy", "SG-4", [rect_solid(f, 8500, 990, 9100, 1010, 2000, 250)], predefined="USERDEFINED", ObjectType="Hanging sign")
    f.write(path)
    print(f"wrote {path}: {len(f.by_type('IfcProduct'))} products")


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "samples")
    build_stairs(str(out / "ada_headroom_stairs.ifc"))
    build_overhead(str(out / "ada_headroom_overhead.ifc"))
