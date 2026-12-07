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

# Clause identifiers we recognise:
#   ADA / ICC style        404.2.3, 1011.5.2
#   NCC (BCA) 2019 style   D2.13, F2.4, H3.2
#   NCC (BCA) 2022 style   D3D14, F4D5, S27C2 (specifications)
CLAUSE_ID = r"(?:[A-J]\d{1,2}[A-Z]\d{1,2}|S\d{1,2}C\d{1,2}|[A-J]\d{1,2}\.\d{1,2}|\d{1,4}(?:\.\d+)+)"
CAPTION = re.compile(rf"^\s*fig(?:ure)?\.?\s*({CLAUSE_ID}|\d+)(?:\s*\(?[a-z]\)?(?![a-z]))?(?=\s*(?:$|[:.\-–]?\s*[A-Z(]))", re.I)
TABLE_CAPTION = re.compile(r"^\s*table\s+\S+", re.I)
# a heading: clause id at the start of a line, then (maybe after a line break) a capitalised word
HEADING = re.compile(rf"^[ \t]*({CLAUSE_ID})[ \t]*\n?[ \t]*(?=[A-Z][a-z]|[A-Z]-)", re.M)
SECTION_START = HEADING


@dataclass
class Figure:
    id: str
    page: int  # 1-based
    caption: str
    bbox: list[float]
    file: str
    number: str = ""  # figure number from the caption, e.g. 404.2.3 or D3D14
    links: list = None  # related clauses, filled by link_figures()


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
            if CAPTION.match(text) or TABLE_CAPTION.match(text):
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
                if TABLE_CAPTION.match(caption):
                    continue  # ruled tables are drawings too; they are not figures
                region |= cr
            region = (region + (-6, -6, 6, 6)) & page.rect
            fid = f"p{pno}_f{len(figures) + 1}"
            fname = f"{fid}.png"
            page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=region).save(out_dir / fname)
            figures.append(Figure(fid, pno, caption or f"Unlabelled graphic on page {pno}", [round(v, 1) for v in region], fname, _fig_number(caption)))
    figs = [asdict(f) for f in figures]
    sections = split_sections(pages)
    link_figures(figs, sections)
    return {"name": Path(pdf_path).name, "pages": pages, "sections": sections, "figures": figs}


def split_sections(pages: list[dict]) -> list[dict]:
    """Cut the document text at clause headings. Each section keeps its id, title and page."""
    offsets, text = [], ""
    for p in pages:
        offsets.append((len(text), p["page"]))
        text += p["text"] + "\n"
    heads = list(HEADING.finditer(text))
    best: dict[str, dict] = {}
    order: list[str] = []
    for k, m in enumerate(heads):
        end = heads[k + 1].start() if k + 1 < len(heads) else len(text)
        body = re.sub(r"[ \t]+\n", "\n", text[m.start() : end]).strip()
        cid = m.group(1)
        if len(body) < len(cid) + 3:
            continue
        # tables of contents and running headers repeat ids; keep the occurrence with the longest body
        if cid in best and len(best[cid]["text"]) >= len(body):
            continue
        page = max(pg for off, pg in offsets if off <= m.start())
        title = body[len(cid) :].strip().split("\n")[0]
        title = re.split(r"(?<=[a-z])\.\s", title)[0][:90]
        if cid not in best:
            order.append(cid)
        title = re.sub(r"\s+\d+$", "", title)  # page number left by a contents line
        best[cid] = {"id": cid, "title": title, "page": page, "text": body[:6000]}
    return [best[c] for c in order]


def _fig_number(caption: str) -> str:
    m = CAPTION.match(caption)
    return m.group(1) if m else ""


def link_figures(figures: list[dict], sections: list[dict]) -> None:
    """Attach related clauses to each figure.

    caption:   the figure number names the clause (Figure 404.2.3 -> 404.2.3; Figure 404.2.4.1
               -> 404.2.4.1 or its parent 404.2.4; Figure D3D14a -> D3D14)
    reference: the clause text cites the figure ("... shown in Figure D3D14").
    """
    by_id = {s["id"]: s for s in sections}
    # sections that cite many figures are lists of figures or indexes, not the governing clauses
    any_fig = re.compile(rf"fig(?:ure)?s?\.?\s*({CLAUSE_ID}|\d+)", re.I)
    listing = {s["id"] for s in sections if len(set(any_fig.findall(s["text"]))) > 8}
    for f in figures:
        num = f.get("number") or _fig_number(f["caption"])
        f["number"] = num
        links = []
        if num:
            cand = num
            while cand:
                if cand in by_id:
                    links.append({"clause": cand, "title": by_id[cand]["title"], "page": by_id[cand]["page"], "how": "caption"})
                    break
                cand = cand.rsplit(".", 1)[0] if "." in cand else ""
            cite = re.compile(rf"fig(?:ure)?s?\.?\s*(?:[\w.]+\s*(?:,|and|&|to)\s*)*{re.escape(num)}(?![\d.]*\d)", re.I)
            for s in sections:
                if s["id"] in listing or s["id"] in {l["clause"] for l in links}:
                    continue
                if cite.search(s["text"]):
                    links.append({"clause": s["id"], "title": s["title"], "page": s["page"], "how": "reference"})
        f["links"] = links


def find_clause(pages: list[dict], number: str, sections: list[dict] | None = None) -> str:
    """Text of a clause by its id (e.g. '404.2.3' or 'D3D14'), up to the next heading."""
    for s in sections or split_sections(pages):
        if s["id"].lower() == number.lower():
            return s["text"]
    return ""


def figures_for_clause(figures: list[dict], number: str) -> list[dict]:
    """Figures linked to a clause or to one of its sub-clauses."""
    out = []
    for f in figures:
        for l in f.get("links") or []:
            if l["clause"] == number or l["clause"].startswith(number + "."):
                out.append(f)
                break
    return out
