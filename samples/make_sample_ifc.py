"""Build a small IFC4 test model for the ADA pilot clauses.

Layout (plan, mm). A corridor runs along the south side; three rooms sit north of it.

    y=5000 +-----------------------------------------------+
           |            |               |                  |
           | Toilet A   |  Toilet B     |  Office          |
           | (too tight)|  (compliant)  |                  |
    y=1800 +---D-A------+-----D-B-------+------D-C---------+
           |                 Corridor                      |
    y=0    +-----------------------------------------------+
           x=0        1800            4400               9000

Deliberate test cases:
  * D-A  overall 850  -> clear width fails either way.
  * D-B  overall 1000 -> passes either way.
  * D-C  overall 950  -> passes if the door leaf is ignored (850), fails if the clear
         width is measured from the face of the open door to the stop, as Figure 404.2.3
         shows (810 < 815). Reading the figure changes the verdict.
  * Toilet A: 1700 x 3100 room with the WC centreline 550 from the side wall (fails 604.2)
    and a vanity that leaves no 1525 turning circle (fails 603.2.1 / 304.3.1).
  * Toilet B: WC centreline 430 from the side wall (passes), turning circle fits.

Run:  python samples/make_sample_ifc.py samples/ada_pilot.ifc
"""

from __future__ import annotations

import sys

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.api.context
import ifcopenshell.api.geometry
import ifcopenshell.api.material
import ifcopenshell.api.pset
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.aggregate
import ifcopenshell.api.type
import ifcopenshell.api.unit
import numpy as np

WALL_T = 100.0
STOREY_H = 3000.0


def rect_solid(f, x0, y0, x1, y1, z0, h):
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    profile = f.createIfcRectangleProfileDef(
        "AREA", None, f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((cx, cy))), abs(x1 - x0), abs(y1 - y0)
    )
    pos = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, z0)))
    return f.createIfcExtrudedAreaSolid(profile, pos, f.createIfcDirection((0.0, 0.0, 1.0)), h)


def body(f, ctx, solids):
    return f.createIfcShapeRepresentation(ctx, "Body", "SweptSolid", solids)


def place(f, product, x=0.0, y=0.0, z=0.0, rot_deg=0.0):
    m = np.eye(4)
    a = np.radians(rot_deg)
    m[:3, :3] = [[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]]
    m[:3, 3] = [x, y, z]
    ifcopenshell.api.geometry.edit_object_placement(f, product=product, matrix=m, is_si=False)


def build(path: str) -> None:
    f = ifcopenshell.file(schema="IFC4")
    project = ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name="FigureACC ADA pilot")
    units = [
        ifcopenshell.api.unit.add_si_unit(f, unit_type="LENGTHUNIT", prefix="MILLI"),
        ifcopenshell.api.unit.add_si_unit(f, unit_type="AREAUNIT"),
        ifcopenshell.api.unit.add_si_unit(f, unit_type="PLANEANGLEUNIT"),
    ]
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

    def element(cls, name, solids=None, predefined=None, **attrs):
        e = ifcopenshell.api.root.create_entity(f, ifc_class=cls, name=name, predefined_type=predefined)
        for k, v in attrs.items():
            setattr(e, k, v)
        place(f, e)
        if solids:
            ifcopenshell.api.geometry.assign_representation(f, product=e, representation=body(f, ctx, solids))
        ifcopenshell.api.spatial.assign_container(f, products=[e], relating_structure=storey)
        return e

    # ---- walls: centred on grid lines, door gaps left open -----------------------
    t = WALL_T / 2
    walls = [
        ("W-S", (0 - t, 0 - t, 9000 + t, 0 + t)),
        ("W-N", (0 - t, 5000 - t, 9000 + t, 5000 + t)),
        ("W-W", (0 - t, 0 - t, 0 + t, 5000 + t)),
        ("W-E", (9000 - t, 0 - t, 9000 + t, 5000 + t)),
        ("W-AB", (1800 - t, 1800, 1800 + t, 5000)),
        ("W-BC", (4400 - t, 1800, 4400 + t, 5000)),
    ]
    # corridor wall (y=1800) with door gaps: D-A x 400..1250, D-B x 2500..3500, D-C x 6000..6950
    gaps = [(400, 1250), (2500, 3500), (6000, 6950)]
    xs = [0 - t] + [v for g in gaps for v in g] + [9000 + t]
    for i in range(0, len(xs), 2):
        walls.append((f"W-C{i // 2 + 1}", (xs[i], 1800 - t, xs[i + 1], 1800 + t)))
    # deep opening at D-B: reveal walls on the Toilet B side make the doorway 650 mm deep
    # (ADA 404.2.3: openings more than 610 mm deep need 915 mm clear width)
    walls += [("W-R1", (2400, 1800 + t, 2500, 1800 + 600)), ("W-R2", (3500, 1800 + t, 3600, 1800 + 600))]
    for name, (x0, y0, x1, y1) in walls:
        element("IfcWall", name, [rect_solid(f, x0, y0, x1, y1, 0, STOREY_H)], predefined="SOLIDWALL")

    # ---- spaces (interior faces) --------------------------------------------------
    spaces = [
        ("Corridor", "CORRIDOR", (0 + t, 0 + t, 9000 - t, 1800 - t)),
        ("Toilet A", "TOILET", (0 + t, 1800 + t, 1800 - t, 5000 - t)),
        ("Toilet B", "TOILET", (1800 + t, 1800 + t, 4400 - t, 5000 - t)),
        ("Office", "OFFICE", (4400 + t, 1800 + t, 9000 - t, 5000 - t)),
    ]
    for name, usage, (x0, y0, x1, y1) in spaces:
        s = ifcopenshell.api.root.create_entity(f, ifc_class="IfcSpace", name=name, predefined_type="INTERNAL")
        s.LongName = name
        place(f, s)
        ifcopenshell.api.geometry.assign_representation(f, product=s, representation=body(f, ctx, [rect_solid(f, x0, y0, x1, y1, 0, STOREY_H - 200)]))
        ifcopenshell.api.aggregate.assign_object(f, products=[s], relating_object=storey)
        pset = ifcopenshell.api.pset.add_pset(f, product=s, name="Pset_SpaceCommon")
        ifcopenshell.api.pset.edit_pset(f, pset=pset, properties={"Reference": usage})

    # ---- doors: real door geometry with lining and panel properties -------------
    panel_depth = 40.0
    doors = [("D-A", 400, 850, 100.0), ("D-B", 2500, 1000, 650.0), ("D-C", 6000, 950, 100.0)]  # name, x, width, lining depth
    for name, x, w, depth in doors:
        lining = {"LiningDepth": depth, "LiningThickness": 50.0}
        dtype = ifcopenshell.api.root.create_entity(f, ifc_class="IfcDoorType", name=f"Door {w}", predefined_type="DOOR")
        dtype.OperationType = "SINGLE_SWING_LEFT"
        rep = ifcopenshell.api.geometry.add_door_representation(
            f, context=ctx, overall_height=2100.0, overall_width=float(w), operation_type="SINGLE_SWING_LEFT",
            lining_properties=lining, panel_properties={"PanelDepth": panel_depth}, unit_scale=0.001,
        )
        props = [
            f.createIfcDoorLiningProperties(ifcopenshell.guid.new(), None, f"{name} lining", None, lining["LiningDepth"], lining["LiningThickness"]),
            f.createIfcDoorPanelProperties(ifcopenshell.guid.new(), None, f"{name} panel", None, panel_depth, "SWINGING", 1.0, "LEFT", None),
        ]
        dtype.HasPropertySets = props
        d = ifcopenshell.api.root.create_entity(f, ifc_class="IfcDoor", name=name, predefined_type="DOOR")
        d.OverallWidth, d.OverallHeight = float(w), 2100.0
        place(f, d, x, 1800 - t, 0)
        ifcopenshell.api.geometry.assign_representation(f, product=d, representation=rep)
        ifcopenshell.api.type.assign_type(f, related_objects=[d], relating_type=dtype)
        ifcopenshell.api.spatial.assign_container(f, products=[d], relating_structure=storey)

    # ---- things that project into door openings (ADA 404.2.3 projections, exception 2) --------
    # latch-side jamb faces: D-A x=1200, D-B x=3450, D-C x=6900 (door x + width - lining)
    def proxy(name, kind, x0, y0, x1, y1, z0, z1):
        e = element("IfcBuildingElementProxy", name, [rect_solid(f, x0, y0, x1, y1, z0, z1 - z0)])
        e.ObjectType = kind
        return e

    proxy("Closer-A", "DOOR_CLOSER", 1200 - 120, 1760, 1220, 1840, 1990, 2080)  # 120 deep, high: exempt by exception 2
    proxy("Rail-B", "HANDRAIL", 3450 - 80, 2000, 3470, 2300, 700, 900)  # 80 deep, starts below 865
    proxy("Sign-C", "SIGN", 6900 - 130, 1760, 6920, 1790, 1300, 1500)  # 130 deep at eye height

    # ---- fixtures ------------------------------------------------------------------
    def wc(name, centre_x, back_y):
        # 380 wide pan with a 200 deep cistern against the north (rear) wall
        sols = [
            rect_solid(f, centre_x - 190, back_y - 700, centre_x + 190, back_y - 200, 0, 420),
            rect_solid(f, centre_x - 250, back_y - 200, centre_x + 250, back_y, 0, 800),
        ]
        return element("IfcSanitaryTerminal", name, sols, predefined="TOILETPAN")

    side_a = 0 + t  # Toilet A west interior face
    side_b = 1800 + t  # Toilet B west interior face
    wc("WC-A", side_a + 550, 5000 - t)
    wc("WC-B", side_b + 430, 5000 - t)
    # vanity in toilet A along the east wall, eats the turning space
    element("IfcSanitaryTerminal", "Vanity-A", [rect_solid(f, 1750 - 550, 2600, 1750, 4200, 0, 850)], predefined="WASHHANDBASIN")
    element("IfcSanitaryTerminal", "Lavatory-B", [rect_solid(f, 4350 - 500, 4300, 4350, 4950, 0, 850)], predefined="WASHHANDBASIN")

    # ---- floor coverings with material layer sets (ADA 302.2 pile height) ---------------
    # Pile height is measured from the top of the pile to the top of the backing (Figure 302.2 and
    # Advisory 302.2): only the pile layer counts. CP-2 is the datum trap: pile 10 mm passes, but its
    # whole build-up (pile + backing + pad = 16 mm) would fail. All layers stored top first. Coverings stay
    # out of the door clear floor spaces so the door rules keep their verdicts.
    mats: dict[str, object] = {}

    def layered(name, x0, y0, x1, y1, layers, object_type):
        total = sum(t for _, _, t in layers)
        e = element("IfcCovering", name, [rect_solid(f, x0, y0, x1, y1, 0, total)], predefined="FLOORING", ObjectType=object_type)
        lset = ifcopenshell.api.material.add_material_set(f, name=f"{name} build-up", set_type="IfcMaterialLayerSet")
        for layer_name, mat_name, t in layers:
            m = mats.get(mat_name) or mats.setdefault(mat_name, ifcopenshell.api.material.add_material(f, name=mat_name, category="textile" if "arpet" in mat_name else "plastic"))
            layer = ifcopenshell.api.material.add_layer(f, layer_set=lset, material=m)
            ifcopenshell.api.material.edit_layer(f, layer=layer, attributes={"LayerThickness": float(t), "Name": layer_name})
        ifcopenshell.api.material.assign_material(f, products=[e], type="IfcMaterialLayerSet", material=lset)
        return e

    layered("CP-1", 4500, 1900, 5300, 3300, [("Pile", "Carpet pile (nylon loop)", 8), ("Backing", "Carpet backing", 3)], "Carpet")
    layered("CP-2", 7500, 100, 8900, 1600, [("Pile", "Carpet pile (nylon cut)", 10), ("Backing", "Carpet backing", 3), ("Pad", "Carpet pad (foam)", 3)], "Carpet")
    layered("CT-3", 7600, 1900, 8900, 3300, [("Pile", "Carpet tile pile", 6), ("Backing", "Carpet tile backing", 5)], "Carpet tile")
    layered("CP-4", 4500, 3500, 6400, 4900, [("Pile", "Carpet pile (shag)", 14), ("Backing", "Carpet backing", 3)], "Carpet")
    layered("VF-5", 6500, 3500, 8900, 4900, [("Wear layer", "Vinyl sheet", 3)], "Vinyl")


    # ---- grates and drain covers with openings (ADA 302.3) ------------------------------
    # Plates recessed flush with the floor (top at z=0), openings modelled as voids of the profile.
    # The Corridor's long axis (x) is the dominant direction of travel. Expected verdicts:
    #   G-1 slots 12 x 60, long side along y (across travel): opening pass, orientation pass. Measuring the
    #       long side (60) or diagonal (61) instead of the short side would fail it: the sphere / figure trap.
    #   G-2 slots 15 x 60 along y: opening fail, orientation pass.
    #   G-3 slots 12 x 60 along x (with travel): opening pass, orientation fail.
    #   FD-4 round holes 14 mm: opening fail, not elongated (orientation n/a).
    #   FD-5 square holes 12 x 12: opening pass (diagonal 17 would fail), not elongated.
    def poly(pts):
        return f.createIfcPolyline([f.createIfcCartesianPoint((float(x), float(y))) for x, y in [*pts, pts[0]]])

    def rect_pts(cx, cy, w, h):
        return [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)]

    def grate(name, cls_type, object_type, cx, cy, size, holes, depth=25.0):
        inner = []
        for kind, hx, hy, a, b in holes:
            if kind == "rect":
                inner.append(poly(rect_pts(cx + hx, cy + hy, a, b)))
            else:
                inner.append(f.createIfcCircle(f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((float(cx + hx), float(cy + hy)))), a / 2))
        prof = f.createIfcArbitraryProfileDefWithVoids("AREA", None, poly(rect_pts(cx, cy, size, size)), inner)
        pos = f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, -depth)))
        solid = f.createIfcExtrudedAreaSolid(prof, pos, f.createIfcDirection((0.0, 0.0, 1.0)), depth)
        return element("IfcWasteTerminal", name, [solid], predefined=cls_type, ObjectType=object_type)

    def slots(w, h):  # 2 rows x 8 columns, pitch 30 mm across the short side
        return [("rect", -105 + 30 * c, dy, w, h) for c in range(8) for dy in (-45, 45)]

    def grid(kind, d, n=4, pitch=40):
        return [(kind, -pitch * (n - 1) / 2 + pitch * c, -pitch * (n - 1) / 2 + pitch * r, d, d) for c in range(n) for r in range(n)]

    grate("G-1", "FLOORWASTE", "Trench grate", 1000, 300, 300, slots(12, 60))
    grate("G-2", "FLOORWASTE", "Trench grate", 1800, 300, 300, slots(15, 60))
    grate("G-3", "FLOORWASTE", "Trench grate", 4200, 300, 300, [("rect", dx, dy, h, w) for _, dy, dx, w, h in slots(12, 60)])
    grate("FD-4", "FLOORTRAP", "Floor drain cover", 5000, 300, 200, grid("circle", 14))
    grate("FD-5", "FLOORTRAP", "Floor drain cover", 5700, 300, 200, grid("rect", 12))

    f.write(path)
    print(f"wrote {path}: {len(f.by_type('IfcProduct'))} products")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "samples/ada_pilot.ifc")
