"""Orthographic drawings of BIM elements (plan, section, elevation) for visual comparison.

A vision model compares these drawings with the figures of a regulation. The drawings follow
architectural conventions so they look like the figures they are compared with: elements cut by
the plane are filled dark, elements beyond it are drawn as light silhouettes with their visible
edges, the target elements are outlined and tagged T1, T2, ..., and the frame carries millimetre
ticks so lengths can be read off the picture. Nothing here knows about any rule.

Rendering uses PyMuPDF (vector drawing, then rasterised), so no plotting library is needed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pymupdf
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.ops import polygonize, unary_union

from .model import Model

VIEWS = ("plan", "section", "elevation")
SKIP = ("IfcOpeningElement", "IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcAnnotation", "IfcGrid", "IfcVirtualElement")
TARGET = (0.90, 0.38, 0.0)
INK = (0.12, 0.12, 0.12)
CUT_FILL = (0.35, 0.35, 0.37)
BEYOND_FILL = (0.90, 0.90, 0.88)
TARGET_FILL = (1.0, 0.86, 0.70)
LAYER_FILLS = [(0.98, 0.80, 0.55), (0.80, 0.72, 0.62), (0.70, 0.78, 0.86), (0.82, 0.86, 0.70), (0.86, 0.76, 0.86)]


@dataclass
class Frame:
    """View basis: image right = u, image up = v, depth d (larger = nearer the viewer)."""

    u: np.ndarray
    v: np.ndarray
    d: np.ndarray
    label: str

    def project(self, pts: np.ndarray) -> np.ndarray:
        return np.stack([pts @ self.u, pts @ self.v], axis=-1)


def _frame(view: str, along: str) -> Frame:
    X, Y, Z = np.eye(3)
    if view == "plan":
        return Frame(X, Y, Z, "plan, looking down (-Z); image right = +X, up = +Y")
    if along == "x":  # cut line runs along X; looking toward +Y
        return Frame(X, Z, -Y, "looking toward +Y; image right = +X, up = +Z")
    return Frame(-Y, Z, -X, "looking toward +X; image right = -Y, up = +Z")


@dataclass
class Snapshot:
    png: bytes
    meta: dict = field(default_factory=dict)


def _nice(step: float) -> float:
    e = 10 ** math.floor(math.log10(step))
    for m in (1, 2, 2.5, 5, 10):
        if m * e >= step:
            return m * e
    return 10 * e


def _polys(g) -> list[Polygon]:
    if g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    if isinstance(g, MultiPolygon):
        return list(g.geoms)
    return [p for p in getattr(g, "geoms", []) if isinstance(p, Polygon)]


def _silhouette(uv: np.ndarray, faces: np.ndarray) -> list[Polygon]:
    tris = [Polygon(uv[f]) for f in faces]
    tris = [t for t in tris if t.is_valid and t.area > 1e-3]
    return _polys(unary_union(tris).buffer(0)) if tris else []


def _visible_edges(verts: np.ndarray, faces: np.ndarray, d: np.ndarray, crease_deg: float = 25.0) -> np.ndarray:
    """Edges worth drawing: creases and boundaries of faces that face the viewer. (k, 2) vertex ids."""
    a, b, c = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    ok = ln > 1e-9
    n[ok] /= ln[ok, None]
    front = (n @ d) > 1e-6
    # weld coincident vertices so shared edges are found
    key = np.round(verts, 1)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    f = inv[faces]
    edges: dict[tuple[int, int], list[int]] = {}
    for fi, (i, j, k) in enumerate(f):
        for e in ((i, j), (j, k), (k, i)):
            edges.setdefault((min(e), max(e)), []).append(fi)
    out = []
    cos_t = math.cos(math.radians(crease_deg))
    rep = {}
    for vi, w in enumerate(inv):
        rep.setdefault(w, vi)
    for (i, j), fs in edges.items():
        fr = [x for x in fs if front[x]]
        if not fr:
            continue
        if len(fs) == 1 or len(fr) != len(fs) or (len(fs) == 2 and float(n[fs[0]] @ n[fs[1]]) < cos_t):
            out.append((rep[i], rep[j]))
    return np.array(out, dtype=int).reshape(-1, 2)


def _cut(verts: np.ndarray, faces: np.ndarray, normal: np.ndarray, offset: float, fr: Frame) -> list[Polygon]:
    """Section of a closed mesh with the plane normal . x = offset, as polygons in view coordinates."""
    s = verts @ normal - offset
    segs = []
    for f in faces:
        sv = s[f]
        if sv.min() > 0 or sv.max() < 0:
            continue
        pts = []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            si, sj = sv[i], sv[j]
            if (si > 0) != (sj > 0):
                t = si / (si - sj)
                pts.append(verts[f[i]] + t * (verts[f[j]] - verts[f[i]]))
            elif si == 0:
                pts.append(verts[f[i]])
        if len(pts) >= 2:
            p, q = fr.project(np.array(pts[:2]))
            if np.linalg.norm(p - q) > 1e-3:
                segs.append(LineString([tuple(np.round(p, 2)), tuple(np.round(q, 2))]))
    if not segs:
        return []
    polys = list(polygonize(unary_union(segs)))
    if not polys:
        return []
    # nested rings (a hole inside a solid) polygonize into both; even-odd keeps the solid part
    out = None
    for p in sorted(polys, key=lambda p: -p.area):
        out = p if out is None else out.symmetric_difference(p)
    return _polys(out.buffer(0))


def render(
    model: Model,
    targets: list[int],
    view: str = "plan",
    along: str = "x",
    cut_mm: float | None = None,
    window_mm: list[float] | None = None,
    center_mm: list[float] | None = None,
    margin_mm: float = 600.0,
    context: bool = True,
    labels: str = "targets",
    dimensions: bool = True,
    width_px: int = 1400,
    tags: dict[int, str] | None = None,
) -> Snapshot:
    """Draw the target elements (STEP ids) and their surroundings.

    view: 'plan' (horizontal cut at cut_mm, absolute Z; default 1000 mm above the lowest target),
    'section' (vertical cut; along='x' cuts a plane parallel to X at Y = cut_mm, along='y' a plane
    parallel to Y at X = cut_mm; default through the targets' centre), 'elevation' (no cut).
    window_mm [w, h]: size of the drawn area in mm (image right x up), default the targets'
    extent plus margin_mm. center_mm [u, v]: centre of the window in view coordinates (default the
    targets' centre). labels: 'targets' or 'all' (also names the surrounding elements)."""
    if view not in VIEWS:
        raise ValueError(f"view must be one of {VIEWS}")
    if along not in ("x", "y"):
        raise ValueError("along must be 'x' or 'y'")
    fr = _frame(view, along)
    geo = {i: model.geometry(i) for i in targets}
    targets = [i for i in targets if geo[i] is not None]
    if not targets:
        raise ValueError("None of the target elements has geometry.")
    lo = np.min([geo[i].bbox_min for i in targets], axis=0)
    hi = np.max([geo[i].bbox_max for i in targets], axis=0)
    mid = (lo + hi) / 2

    normal = None
    if view == "plan":
        cut = float(cut_mm) if cut_mm is not None else float(lo[2] + 1000.0)
        normal = np.array([0, 0, 1.0])
    elif view == "section":
        normal = np.array([0, 1.0, 0]) if along == "x" else np.array([1.0, 0, 0])
        cut = float(cut_mm) if cut_mm is not None else float(mid @ normal)
    else:
        cut = None

    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    tuv = fr.project(corners)
    tmin, tmax = tuv.min(axis=0), tuv.max(axis=0)
    c = np.array(center_mm, dtype=float) if center_mm else (tmin + tmax) / 2
    if window_mm:
        w, h = float(window_mm[0]), float(window_mm[1])
    else:
        ext = tmax - tmin
        w = ext[0] + 2 * margin_mm
        h = ext[1] + 2 * (margin_mm if view == "plan" else min(margin_mm, max(50.0, ext[1])))
        if view != "plan":  # thin things (floor finishes) still get a readable band
            h = max(h, 0.12 * w)
    w, h = max(w, 10.0), max(h, 10.0)
    umin, umax, vmin, vmax = c[0] - w / 2, c[0] + w / 2, c[1] - h / 2, c[1] + h / 2
    win = Polygon([(umin, vmin), (umax, vmin), (umax, vmax), (umin, vmax)])

    # which elements to draw, nearest last
    ids = list(targets)
    if context:
        model.tessellate_all()
        for el in model.ifc.by_type("IfcProduct"):
            i = el.id()
            if i in geo or any(el.is_a(s) for s in SKIP):
                continue
            g = model.geometry(i)
            if g is None:
                continue
            cuv = fr.project(np.array([[x, y, z] for x in (g.bbox_min[0], g.bbox_max[0]) for y in (g.bbox_min[1], g.bbox_max[1]) for z in (g.bbox_min[2], g.bbox_max[2])]))
            a, b = cuv.min(axis=0), cuv.max(axis=0)
            if a[0] > umax or b[0] < umin or a[1] > vmax or b[1] < vmin:
                continue
            ids.append(i)
            geo[i] = g
    drawn, cuts = [], {}
    for i in ids:
        g = geo[i]
        el_is_space = model.element(i).is_a("IfcSpace")
        dd = g.verts @ fr.d
        if cut is not None:
            near = cut if view == "plan" else -cut  # depth of the cut plane along fr.d
            if view == "plan":
                if g.bbox_min[2] > cut:  # above the cut: not seen in plan
                    continue
            else:
                if dd.min() > near + 1e-6:  # in front of the plane: removed
                    continue
            if not el_is_space and dd.min() <= near <= dd.max():
                cuts[i] = _cut(g.verts, g.faces, normal, cut, fr)
        drawn.append((float(dd.max()), i, el_is_space))
    tset = set(targets)
    if view == "elevation":  # nothing wholly in front of the targets hides them
        front = max(float((geo[i].verts @ fr.d).max()) for i in targets)
        drawn = [x for x in drawn if x[1] in tset or float((geo[x[1]].verts @ fr.d).min()) < front - 1e-6]
    drawn.sort(key=lambda x: (x[1] in tset, x[0]))  # targets on top, the rest far to near

    # page set-up: frame with room for ticks and labels
    W = width_px / 1.5
    ml, mr, mt, mb = 56.0, 200.0, 40.0, 44.0
    s = (W - ml - mr) / w
    H = h * s + mt + mb
    if H > 1.6 * W:
        s = (1.6 * W - mt - mb) / h
        H = 1.6 * W
    if H < 240:
        H = 240.0
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    ox, oy = ml, mt + (H - mt - mb - h * s) / 2

    def P(uv):
        uv = np.asarray(uv, dtype=float)
        return pymupdf.Point(ox + (uv[0] - umin) * s, oy + (vmax - uv[1]) * s)

    def poly(sh, p: Polygon, color, fill, width=0.6, dashes=None, fill_opacity=1.0):
        p = p.intersection(win)
        for q in _polys(p):
            pts = [P(x) for x in q.exterior.coords]
            if len(pts) < 3:
                continue
            sh.draw_polyline(pts)
            sh.finish(color=color, fill=fill, width=width, dashes=dashes, closePath=True, fill_opacity=fill_opacity)
            for ring in q.interiors:
                sh.draw_polyline([P(x) for x in ring.coords])
                sh.finish(color=color, fill=(1, 1, 1), width=width, closePath=True)

    sh = page.new_shape()
    sh.draw_rect(pymupdf.Rect(ox, oy, ox + w * s, oy + h * s))
    sh.finish(color=None, fill=(1, 1, 1))
    clip_note = []
    for _, i, is_space in drawn:
        g = geo[i]
        uv = fr.project(g.verts)
        if is_space:
            if view == "plan":
                for p in _silhouette(uv, g.faces):
                    poly(sh, p, (0.55, 0.65, 0.8), None, 0.5, dashes="[4 3] 0")
            continue
        is_t = i in tset
        for p in _silhouette(uv, g.faces):
            poly(sh, p, None, TARGET_FILL if is_t else BEYOND_FILL)
        e = _visible_edges(g.verts, g.faces, fr.d)
        for a, b in e:
            seg = LineString([uv[a], uv[b]]).intersection(win)
            if seg.is_empty or seg.length < 1e-6 or seg.geom_type != "LineString":
                continue
            sh.draw_line(P(seg.coords[0]), P(seg.coords[-1]))
        sh.finish(color=TARGET if is_t else (0.45, 0.45, 0.45), width=0.7 if is_t else 0.4)
        for p in cuts.get(i, []):
            poly(sh, p, INK, TARGET if is_t else CUT_FILL, 1.4 if is_t else 1.0)
    sh.commit()

    # material layers of horizontal targets in section: drawn inside the cut, labelled at the right
    layer_notes = []
    if view == "section":
        sh = page.new_shape()
        for i in targets:
            g = geo[i]
            ext = g.bbox_max - g.bbox_min
            layers = model.material_layers(i)
            if not layers or not cuts.get(i) or ext[2] > min(ext[0], ext[1]):
                continue
            total = sum(l["thickness_mm"] for l in layers)
            if abs(total - ext[2]) > 1.5:
                layer_notes.append(f"{model.element(i).Name}: layers sum to {total} mm but the body is {round(float(ext[2]), 1)} mm thick; layers not drawn")
                continue
            top = float(g.bbox_max[2])
            cu = unary_union(cuts[i])
            for k, l in enumerate(layers):  # first layer = top face, as the layer set lists them
                bot = top - l["thickness_mm"]
                band = cu.intersection(Polygon([(umin, bot), (umax, bot), (umax, top), (umin, top)]))
                poly(sh, band, INK, LAYER_FILLS[k % len(LAYER_FILLS)], 0.5)
                top = bot
        sh.commit()

    # dimensions of the targets (overall extents in this view)
    ann = page.new_shape()
    txt = []
    if dimensions and len(targets) <= 8:
        L, R, T, B = ox, ox + w * s, oy, oy + h * s
        for i in targets:
            uv = fr.project(geo[i].verts)
            a, b = uv.min(axis=0), uv.max(axis=0)
            pa, pb = P((a[0], a[1])), P((b[0], b[1]))  # pa lower-left, pb upper-right on the page
            if L - 0.5 <= pa.x and pb.x <= R + 0.5:  # whole width visible: dimension it
                y = pa.y + 12 if pa.y + 22 < B else pb.y - 12 if pb.y - 22 > T else min(max(pa.y - 8, T + 8), B - 8)
                ann.draw_line(pymupdf.Point(pa.x, y), pymupdf.Point(pb.x, y))
                for x in (pa.x, pb.x):
                    ann.draw_line(pymupdf.Point(x, y - 4), pymupdf.Point(x, y + 4))
                v = float(b[0] - a[0])
                txt.append(((pa.x + pb.x) / 2 - 10, y + 10 if y > pa.y else y - 4, f"{round(v, 1) if v < 100 else round(v)}", 0))
            if T - 0.5 <= pb.y and pa.y <= B + 0.5:  # whole height visible
                x = pb.x + 12 if pb.x + 26 < R else pa.x - 12 if pa.x - 26 > L else R - 14
                ann.draw_line(pymupdf.Point(x, pa.y), pymupdf.Point(x, pb.y))
                for yy in (pa.y, pb.y):
                    ann.draw_line(pymupdf.Point(x - 4, yy), pymupdf.Point(x + 4, yy))
                v = float(b[1] - a[1])
                txt.append((x + 10 if x >= pb.x else x - 3, (pa.y + pb.y) / 2 + 10, f"{round(v, 1) if v < 100 else round(v)}", 90))
        ann.finish(color=TARGET, width=0.6)

    # frame, ticks in mm from the lower-left corner of the window
    step = _nice(max(w, h) / 8)
    k = 0.0
    while k <= w + 1e-6:
        x = ox + k * s
        ann.draw_line(pymupdf.Point(x, oy + h * s), pymupdf.Point(x, oy + h * s + 5))
        txt.append((x - 8, oy + h * s + 16, f"{k:g}", 0))
        k += step
    k = 0.0
    while k <= h + 1e-6:
        y = oy + h * s - k * s
        ann.draw_line(pymupdf.Point(ox - 5, y), pymupdf.Point(ox, y))
        txt.append((4, y + 3, f"{k:g}", 0))
        k += step
    ann.draw_rect(pymupdf.Rect(ox, oy, ox + w * s, oy + h * s))
    ann.finish(color=INK, width=0.6)
    # scale bar
    bar = _nice(w / 5)
    bx, by = ox + w * s - bar * s, oy + h * s + 30
    ann.draw_line(pymupdf.Point(bx, by), pymupdf.Point(bx + bar * s, by))
    ann.finish(color=INK, width=2)
    txt.append((bx - 60, by + 3, f"{bar:g} mm", 0))
    ann.commit()

    # tags
    tag_of, tags = tags, []
    for n, i in enumerate(targets, 1):
        uv = fr.project(geo[i].verts)
        a, b = uv.min(axis=0), uv.max(axis=0)
        cc = P(((a[0] + b[0]) / 2, b[1]))
        cc = pymupdf.Point(min(max(cc.x, ox + 4), ox + w * s - 30), min(max(cc.y - 4, oy + 12), oy + h * s - 4))
        tg = (tag_of or {}).get(i, f"T{n}")
        tags.append({"tag": tg, "id": i, "name": model.element(i).Name, "class": model.element(i).is_a()})
        page.insert_text(cc, tg, fontsize=11, color=TARGET, fontname="hebo")
    if labels == "all":
        for _, i, is_space in drawn:
            if i in tset:
                continue
            uv = fr.project(geo[i].verts)
            m = (uv.min(axis=0) + uv.max(axis=0)) / 2
            if umin < m[0] < umax and vmin < m[1] < vmax:
                page.insert_text(P(m), str(model.element(i).Name or model.element(i).is_a())[:24], fontsize=6.5, color=(0.25, 0.35, 0.6) if is_space else (0.35, 0.35, 0.35))
    for x, y, t, rot in txt:
        page.insert_text(pymupdf.Point(x, y), t, fontsize=7.5, color=INK, rotate=rot)

    # header and legend
    what = "ELEVATION (no cut)" if view == "elevation" else f"PLAN, cut at Z = {cut:g} mm" if view == "plan" else f"SECTION, cut plane {'Y' if along == 'x' else 'X'} = {cut:g} mm"
    page.insert_text(pymupdf.Point(ml, 16), what, fontsize=10, color=INK, fontname="hebo")
    page.insert_text(pymupdf.Point(ml, 29), f"{fr.label}. Ticks: mm from the lower-left corner. Window {w:g} x {h:g} mm.", fontsize=7, color=(0.3, 0.3, 0.3))
    lx, ly = ox + w * s + 14, oy + 6
    leg = page.new_shape()
    rows = [(TARGET, "target element, cut"), (TARGET_FILL, "target element, beyond the cut"), (CUT_FILL, "other element, cut"), (BEYOND_FILL, "other element, beyond the cut")]
    for col, _ in rows:
        leg.draw_rect(pymupdf.Rect(lx, ly, lx + 10, ly + 8))
        leg.finish(color=INK, fill=col, width=0.4)
        ly += 13
    leg.commit()
    ly = oy + 6
    for _, t in rows:
        page.insert_text(pymupdf.Point(lx + 14, ly + 7), t, fontsize=7, color=INK)
        ly += 13
    ly += 6
    for t in tags:
        layers = model.material_layers(t["id"]) if view == "section" else []
        page.insert_text(pymupdf.Point(lx, ly + 7), f"{t['tag']}  {t['name'] or ''}"[:34], fontsize=7.5, color=TARGET, fontname="hebo")
        ly += 11
        page.insert_text(pymupdf.Point(lx + 12, ly + 6), t["class"], fontsize=6.5, color=(0.35, 0.35, 0.35))
        ly += 10
        for kk, l in enumerate(layers if t["id"] in cuts else []):
            r = page.new_shape()
            r.draw_rect(pymupdf.Rect(lx + 12, ly + 1, lx + 20, ly + 7))
            r.finish(color=INK, fill=LAYER_FILLS[kk % len(LAYER_FILLS)], width=0.3)
            r.commit()
            page.insert_text(pymupdf.Point(lx + 24, ly + 6.5), f"{l['name'] or 'layer'} {l['thickness_mm']:g} mm, {l['material']}"[:40], fontsize=6.3, color=INK)
            ly += 9
        ly += 4
        if ly > H - 20:
            break

    png = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), alpha=False).tobytes("png")
    meta = {"view": view, "along": along if view != "plan" else None, "cut_mm": cut, "window_mm": [round(float(w), 1), round(float(h), 1)],
            "window_origin_mm": [round(float(umin), 1), round(float(vmin), 1)], "center_mm": [round(float(c[0]), 1), round(float(c[1]), 1)],
            "orientation": fr.label, "targets": tags, "elements_drawn": len(drawn), "elements_cut": len([i for i in cuts if cuts[i]]),
            "notes": layer_notes + clip_note}
    return Snapshot(png, meta)


def describe(meta: dict) -> str:
    """One paragraph that goes with the image to the model."""
    t = ", ".join(f"{x['tag']} = {x['name']} ({x['class']}, #{x['id']})" for x in meta["targets"])
    cut = "no cut" if meta["view"] == "elevation" else f"horizontal cut at Z = {meta['cut_mm']:g} mm" if meta["view"] == "plan" else f"vertical cut, plane {'Y' if meta['along'] == 'x' else 'X'} = {meta['cut_mm']:g} mm"
    s = (f"{meta['view'].upper()} ({cut}; {meta['orientation']}). Window {meta['window_mm'][0]:g} x {meta['window_mm'][1]:g} mm, "
         f"its lower-left corner at view coordinates {meta['window_origin_mm']}. Targets: {t}. "
         f"{meta['elements_drawn']} elements drawn, {meta['elements_cut']} cut by the plane.")
    if meta.get("notes"):
        s += " Notes: " + "; ".join(meta["notes"])
    return s
