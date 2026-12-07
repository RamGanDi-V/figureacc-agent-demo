"""Regulation documents: pull figures out of a PDF and find clause text by number.

Figures in code books are mostly vector drawings, not embedded images, so extraction
clusters the page's vector paths and images into regions, attaches the nearest
"Figure ..." caption, and renders each region (with its caption) to PNG.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path

import pymupdf

CAPTION = re.compile(r"^\s*(fig(?:ure)?\.?\s*[\w.\-()]+)", re.I)
SECTION_START = re.compile(r"^\s*(\d{3}(?:\.\d+)+)\s+[A-Z]", re.M)


@dataclass
class Figure:
    id: str
    page: int  # 1-based
    caption: str
    bbox: list[float]
    file: str


def _merge(rects: list[pymupdf.Rect], gap: float) -> list[pymupdf.Rect]:
    rects = [pymupdf.Rect(r) for r in rects]
    changed = True
    while changed:
        changed = False
        out: list[pymupdf.Rect] = []
        for r in rects:
            for o in out:
                if (r + (-gap, -gap, gap, gap)).intersects(o):
                    o |= r
                    changed = True
                    break
            else:
                out.append(r)
        rects = out
    return rects


def extract_figures(pdf_path: str | Path, out_dir: str | Path, zoom: float = 2.5, min_area_frac: float = 0.01) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf_path)
    pages, figures = [], []
    for pno, page in enumerate(doc, start=1):
        pages.append({"page": pno, "text": page.get_text()})
        parea = page.rect.width * page.rect.height
        captions = []
        for b in page.get_text("blocks"):
            x0, y0, x1, y1, text = b[:5]
            m = CAPTION.match(text)
            if m:
                captions.append((pymupdf.Rect(x0, y0, x1, y1), " ".join(text.split())))
        graphics = []
        try:
            graphics += [pymupdf.Rect(r) for r in page.cluster_drawings(x_tolerance=8, y_tolerance=8)]
        except Exception:
            pass
        graphics += [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
        graphics = [g for g in _merge(graphics, 12) if min_area_frac * parea < g.width * g.height < 0.9 * parea]
        if not graphics:
            continue

        # attach captions; graphics sharing one caption become one figure (multi-panel figures)
        groups: dict[int, list] = {}
        for g in graphics:
            best, best_d = None, 1e9
            for ci, (cr, _) in enumerate(captions):
                overlap = min(g.x1, cr.x1) - max(g.x0, cr.x0)
                if overlap <= 0:
                    continue
                d = cr.y0 - g.y1 if cr.y0 >= g.y1 - 5 else g.y0 - cr.y1 + 20  # prefer captions below
                if -5 <= d < 80 and d < best_d:
                    best, best_d = ci, d
            groups.setdefault(best if best is not None else -1 - len(groups), []).append(g)

        for key, rects in groups.items():
            region = pymupdf.Rect(rects[0])
            for r in rects[1:]:
                region |= r
            caption = ""
            if key >= 0:
                cr, caption = captions[key]
                region |= cr
            region = (region + (-6, -6, 6, 6)) & page.rect
            fid = f"p{pno}_f{len(figures) + 1}"
            fname = f"{fid}.png"
            page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=region).save(out_dir / fname)
            figures.append(Figure(fid, pno, caption or f"Unlabelled graphic on page {pno}", [round(v, 1) for v in region], fname))
    return {"name": Path(pdf_path).name, "pages": pages, "figures": [asdict(f) for f in figures]}


def find_clause(pages: list[dict], number: str) -> str:
    """Text from a section number (e.g. '404.2.3') up to the next numbered section."""
    text = "\n".join(p["text"] for p in pages)
    m = re.search(rf"^\s*{re.escape(number)}\s+\S", text, re.M)
    if not m:
        return ""
    nxt = SECTION_START.search(text, m.end())
    chunk = text[m.start() : nxt.start() if nxt else m.start() + 2000]
    return re.sub(r"[ \t]+\n", "\n", chunk).strip()


def figures_for_clause(figures: list[dict], number: str) -> list[dict]:
    """Figures whose caption names the clause number or one of its parents (404.2.3 -> 404.2)."""
    parts = number.split(".")
    keys = {".".join(parts[:i]) for i in range(2, len(parts) + 1)}
    hits = []
    for f in figures:
        m = re.search(r"(\d{3}(?:\.\d+)*)", f["caption"])
        if m and (m.group(1) in keys or m.group(1).startswith(number + ".")):
            hits.append(f)
    return hits
