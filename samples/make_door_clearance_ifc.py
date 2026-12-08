"""Build a small IFC4 model for ADA 404.2.4.1 (maneuvering clearances at manual swinging doors).

One 150 mm wall along x between a room (north, the pull / swing side) and a corridor (south, the push
side). Six 915 mm single-swing doors (SINGLE_SWING_LEFT: hinge at local -x, i.e. the west jamb; leaf
opens north). Cabinets (IfcFurniture, 900 high) stand near some doors. u = along the doorway from the
hinge-side jamb toward the latch side (doorway 0..915), v = from the wall face on that side.

    door  obstacle (side: u range, v range)         closer | AR1 front/pull  AR2 hinge/pull     AR3 latch/push
    D-1   none                                       no     | pass            pass               pass
    D-2   pull: u 100..500,    v 1300..1600          no     | FAIL            FAIL               pass
    D-3   pull: u -700..-100,  v 200..800 (hinge)    no     | pass            pass               pass
    D-4   pull: u 1415..1715,  v 1400..1700          no     | pass            pass (54/42 alt.)  pass
    D-5   push: u 300..700,    v 1100..1400          yes    | pass            pass               FAIL (48 with closer)
    D-6   push: u 1215..1515,  v 300..800            no     | pass            pass               FAIL

Figure-only traps: the clearance spans the full doorway plus the extension beyond the latch (D-2 for AR1
and AR2, D-5 for AR3: a strip only beyond the latch misses the cabinet). Text traps (reported apart):
D-3 (AR2 extension on the hinge side), D-4 (AR2 alternative 54 / 42), D-5 (closer footnote).

Run:  python samples/make_door_clearance_ifc.py samples/ada_doors.ifc
"""

from __future__ import annotations

import sys
from pathlib import Path

import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.geometry
import ifcopenshell.api.pset
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.type
import ifcopenshell.api.unit
import ifcopenshell.guid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_sample_ifc import body, place, rect_solid  # noqa: E402

H = 2700.0
WALL_T = 150.0
W = 915.0
PITCH = 4500.0
# name, closer, obstacle (side, u0, u1, v0, v1)
DOORS = [("D-1", False, None), ("D-2", False, ("pull", 100, 500, 1300, 1600)), ("D-3", False, ("pull", -700, -100, 200, 800)),
         ("D-4", False, ("pull", 1415, 1715, 1400, 1700)), ("D-5", True, ("push", 300, 700, 1100, 1400)), ("D-6", False, ("push", 1215, 1515, 300, 800))]


def build(path: str) -> None:
    f = ifcopenshell.file(schema="IFC4")
    project = ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name="FigureACC ADA door clearances")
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

    L = len(DOORS) * PITCH + 1500
    for name, long_name, y0, y1 in (("Room-N", "Room", WALL_T, 3500.0), ("Corr-S", "Corridor", -3000.0, 0.0)):
        sp = ifcopenshell.api.root.create_entity(f, ifc_class="IfcSpace", name=name, predefined_type="INTERNAL")
        sp.LongName = long_name
        place(f, sp)
        ifcopenshell.api.geometry.assign_representation(f, product=sp, representation=body(f, ctx, [rect_solid(f, 0, y0, L, y1, 0, H)]))
        ifcopenshell.api.aggregate.assign_object(f, products=[sp], relating_object=storey)
    # the wall, in pieces between the doors
    xs = [1500 + k * PITCH for k in range(len(DOORS))]
    edges = [0.0] + [v for x in xs for v in (x, x + W)] + [L]
    for k in range(0, len(edges), 2):
        element("IfcWall", f"W-{k // 2 + 1}", [rect_solid(f, edges[k], 0, edges[k + 1], WALL_T, 0, H)], predefined="SOLIDWALL")

    lining = {"LiningDepth": WALL_T, "LiningThickness": 50.0}
    dtype = ifcopenshell.api.root.create_entity(f, ifc_class="IfcDoorType", name="Door 915", predefined_type="DOOR")
    dtype.OperationType = "SINGLE_SWING_LEFT"
    dtype.HasPropertySets = [
        f.createIfcDoorLiningProperties(ifcopenshell.guid.new(), None, "lining", None, lining["LiningDepth"], lining["LiningThickness"]),
        f.createIfcDoorPanelProperties(ifcopenshell.guid.new(), None, "panel", None, 40.0, "SWINGING", 1.0, "LEFT", None),
    ]
    for (name, closer, obs), x in zip(DOORS, xs):
        rep = ifcopenshell.api.geometry.add_door_representation(f, context=ctx, overall_height=2100.0, overall_width=W, operation_type="SINGLE_SWING_LEFT",
                                                                 lining_properties=lining, panel_properties={"PanelDepth": 40.0}, unit_scale=0.001)
        d = ifcopenshell.api.root.create_entity(f, ifc_class="IfcDoor", name=name, predefined_type="DOOR")
        d.OverallWidth, d.OverallHeight = W, 2100.0
        place(f, d, x, 0.0, 0)
        ifcopenshell.api.geometry.assign_representation(f, product=d, representation=rep)
        ifcopenshell.api.type.assign_type(f, related_objects=[d], relating_type=dtype)
        ifcopenshell.api.spatial.assign_container(f, products=[d], relating_structure=storey)
        pset = ifcopenshell.api.pset.add_pset(f, product=d, name="Pset_DoorCommon")
        ifcopenshell.api.pset.edit_pset(f, pset=pset, properties={"SelfClosing": closer})
        if obs:
            side, u0, u1, v0, v1 = obs
            y0, y1 = (WALL_T + v0, WALL_T + v1) if side == "pull" else (-v1, -v0)
            element("IfcFurniture", f"CB-{name[2:]}", [rect_solid(f, x + u0, y0, x + u1, y1, 0, 900)], predefined="USERDEFINED", ObjectType="Cabinet")
    f.write(path)
    print(f"wrote {path}: {len(f.by_type('IfcProduct'))} products")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "samples/ada_doors.ifc")
