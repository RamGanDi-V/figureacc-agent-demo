"""Build a small IFC4 model for ADA 604.5.1 (side wall grab bar at water closets).

Five WC compartments in a row (interior 1600 x 1700 mm, open to the south). In each, the WC sits
against the north (rear) wall with its centreline 430 mm from the west (side) wall, and a side wall
grab bar runs along the west wall. Compartment 1 also has a rear wall grab bar (not in scope).

A grab bar is one IfcRailing (USERDEFINED, ObjectType 'Side wall grab bar' / 'Rear wall grab bar'):
a 38 mm tube held 38 mm off the wall, two returns and two 76 mm flanges fixed to the wall.

Figure 604.5.1 dimensions the bar to the centres of its end flanges (the supports), measured from the
rear wall face. Expected verdicts, distances from the rear wall to the support centres:

    bar    near  far   length | AR1 >=1065  AR2 <=305  AR3 >=1370 | measured to the bar's outer ends
    GB-1   280   1380  1100   |  pass        pass       pass      | same verdicts
    GB-2   300   1340  1040   |  FAIL        pass       FAIL      | length 1116 / far 1378 would pass
    GB-3   330   1430  1100   |  pass        FAIL       pass      | near 292 would pass
    GB-4   250   1350  1100   |  pass        pass       FAIL      | far 1388 would pass
    GB-5   450   1210  760    |  FAIL        FAIL       FAIL      | same verdicts
    RB-1   rear wall bar in compartment 1, not a side wall bar: no verdict

Run:  python samples/make_grabbar_ifc.py samples/ada_grabbars.ifc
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
ROOM_W, ROOM_D = 1600.0, 1700.0
TUBE, CLEAR, FLANGE, FLANGE_T, BAR_Z = 38.0, 38.0, 76.0, 10.0, 840.0

# name, near support, far support (from the rear wall face)
BARS = [("GB-1", 280, 1380), ("GB-2", 300, 1340), ("GB-3", 330, 1430), ("GB-4", 250, 1350), ("GB-5", 450, 1210)]


def build(path: str) -> None:
    f = ifcopenshell.file(schema="IFC4")
    project = ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name="FigureACC ADA grab bars")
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

    t = WALL_T / 2
    n = len(BARS)
    pitch = ROOM_W + WALL_T
    y_rear = ROOM_D + t  # wall centre line; interior rear face at ROOM_D
    # rear wall along the whole row, partitions between compartments (side walls); open to the south
    element("IfcWall", "W-Rear", [rect_solid(f, -t, y_rear - t, n * pitch - WALL_T + t, y_rear + t, 0, H)], predefined="SOLIDWALL")
    for k in range(n + 1):
        x = k * pitch - t
        element("IfcWall", f"W-P{k}", [rect_solid(f, x - t, 0, x + t, y_rear + t, 0, H)], predefined="PARTITIONING")

    rear_face = ROOM_D
    for k, (name, near, far) in enumerate(BARS):
        x0 = k * pitch  # interior face of the side (west) wall
        sp = ifcopenshell.api.root.create_entity(f, ifc_class="IfcSpace", name=f"WC {k + 1}", predefined_type="INTERNAL")
        sp.LongName = f"WC compartment {k + 1}"
        place(f, sp)
        ifcopenshell.api.geometry.assign_representation(f, product=sp, representation=body(f, ctx, [rect_solid(f, x0, 0, x0 + ROOM_W, rear_face, 0, H - 200)]))
        ifcopenshell.api.aggregate.assign_object(f, products=[sp], relating_object=storey)

        cx = x0 + 430  # WC centreline 430 from the side wall
        element("IfcSanitaryTerminal", f"WC-{k + 1}", [rect_solid(f, cx - 190, rear_face - 700, cx + 190, rear_face - 200, 0, 420),
                                                     rect_solid(f, cx - 250, rear_face - 200, cx + 250, rear_face, 0, 800)], predefined="TOILETPAN")

        # side wall grab bar along +y/-y on the west wall: supports at y = rear_face - near / - far
        y_n, y_f = rear_face - near, rear_face - far
        z0, z1 = BAR_Z - TUBE / 2, BAR_Z + TUBE / 2
        fz0, fz1 = BAR_Z - FLANGE / 2, BAR_Z + FLANGE / 2
        sols = [rect_solid(f, x0 + CLEAR, y_f - TUBE / 2, x0 + CLEAR + TUBE, y_n + TUBE / 2, z0, TUBE)]  # tube
        for y in (y_n, y_f):
            sols.append(rect_solid(f, x0 + FLANGE_T, y - TUBE / 2, x0 + CLEAR, y + TUBE / 2, z0, TUBE))  # return
            sols.append(rect_solid(f, x0, y - FLANGE / 2, x0 + FLANGE_T, y + FLANGE / 2, fz0, FLANGE))  # flange on the wall
        element("IfcRailing", name, sols, predefined="USERDEFINED", ObjectType="Side wall grab bar")

    # rear wall grab bar in compartment 1 (914 between supports, 900 above floor), runs along x
    x_a, x_b = 430 - 457, 430 + 457
    x_a = max(x_a, 150.0)
    x_b = x_a + 914
    z0, z1 = 900 - TUBE / 2, 900 + TUBE / 2
    sols = [rect_solid(f, x_a - TUBE / 2, rear_face - CLEAR - TUBE, x_b + TUBE / 2, rear_face - CLEAR, z0, TUBE)]
    for x in (x_a, x_b):
        sols.append(rect_solid(f, x - TUBE / 2, rear_face - CLEAR, x + TUBE / 2, rear_face - FLANGE_T, z0, TUBE))
        sols.append(rect_solid(f, x - FLANGE / 2, rear_face - FLANGE_T, x + FLANGE / 2, rear_face, 900 - FLANGE / 2, FLANGE))
    element("IfcRailing", "RB-1", sols, predefined="USERDEFINED", ObjectType="Rear wall grab bar")

    f.write(path)
    print(f"wrote {path}: {len(f.by_type('IfcProduct'))} products")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "samples/ada_grabbars.ifc")
