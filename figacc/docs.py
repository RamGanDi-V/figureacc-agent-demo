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
# case-insensitive only for the word "figure": the title after the number must start with a capital
CAPTION = re.compile(rf"^\s*(?i:fig(?:ure)?)\.?\s*({CLAUSE_ID}|\d+)(?:\s*\(?[a-z]\)?(?![a-z]))?(?=\s*(?:$|[:.\-–]?\s*[A-Z(]))")
TABLE_CAPTION = re.compile(r"^\s*(?:Table|TABLE)\s+[A-Z]?\d[\w.]*")  # not "Table or ledge" (a label)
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
            for k, o in enumerate(out):
                if (r + (-gap, -gap, gap, gap)).intersects(o):
                    out[k] = pymupdf.Rect(o) | r  # (in-place |= on a loop variable would be lost)
                    changed = True
                    break
            else:
                out.append(r)
        rects = out
    return rects


def _frames(page, bars: bool = False) -> list[pymupdf.Rect]:
    """Large stroked rectangles: many code books (e.g. Singapore BCA) draw a box around each
    figure and its caption. Boxes come as 're'/'qu' items or as four lines (one path or four).
    bars=True also builds boxes from thin filled bars (note boxes such as ADA "Note to Reader")."""
    pw = page.rect.width
    big = lambda r: r.width >= 0.3 * pw and r.height >= 40  # noqa: E731
    out, hs, vs = [], [], []
    for d in page.get_drawings():
        items = d.get("items", [])
        for it in items:
            if it[0] == "re" and big(pymupdf.Rect(it[1])):
                out.append(pymupdf.Rect(it[1]))
            elif it[0] == "re" and bars:  # border drawn as thin filled bars
                r = pymupdf.Rect(it[1])
                if r.height < 5 and r.width >= 0.3 * pw:
                    hs.append((r.x0, r.x1, (r.y0 + r.y1) / 2))
                elif r.width < 5 and r.height >= 40:
                    vs.append((r.y0, r.y1, (r.x0 + r.x1) / 2))
            elif it[0] == "qu" and big(it[1].rect):
                out.append(pymupdf.Rect(it[1].rect))
            elif it[0] == "l":
                a, b = it[1], it[2]
                if abs(a.y - b.y) < 1 and abs(a.x - b.x) >= 0.3 * pw:
                    hs.append((min(a.x, b.x), max(a.x, b.x), a.y))
                elif abs(a.x - b.x) < 1 and abs(a.y - b.y) >= 40:
                    vs.append((min(a.y, b.y), max(a.y, b.y), a.x))
    # boxes made of separate lines: two long horizontals joined by verticals at both ends
    tol = 5
    for i, (x0, x1, ya) in enumerate(hs):
        for xb0, xb1, yb in hs[i + 1 :]:
            if abs(x0 - xb0) > tol or abs(x1 - xb1) > tol or abs(ya - yb) < 40:
                continue
            top, bot = min(ya, yb), max(ya, yb)
            side = lambda x: any(abs(vx - x) <= tol and vy0 <= top + tol and vy1 >= bot - tol for vy0, vy1, vx in vs)  # noqa: E731
            if side(x0) and side(x1):
                out.append(pymupdf.Rect(x0, top, x1, bot))
    uniq = []
    for r in out:
        if not any(abs(r.x0 - u.x0) < 1 and abs(r.y0 - u.y0) < 1 and abs(r.x1 - u.x1) < 1 and abs(r.y1 - u.y1) < 1 for u in uniq):
            uniq.append(r)
    return uniq


def _split_stacked(box: pymupdf.Rect, caps: list) -> list | None:
    """A box holding several figures stacked vertically, each closed by its caption:
    cut it below each caption. None when the captions are not stacked."""
    caps = sorted(caps, key=lambda c: c[0].y0)
    if any(b[0].y0 < a[0].y1 for a, b in zip(caps, caps[1:])):
        return None
    parts, top = [], box.y0
    for k, c in enumerate(caps):
        bottom = box.y1 if k == len(caps) - 1 else c[0].y1 + 8  # margin: crops are padded later
        parts.append((pymupdf.Rect(box.x0, top, box.x1, bottom), c))
        top = bottom
    return parts


def _is_text_box(page, region: pymupdf.Rect) -> bool:
    words = page.get_text("words", clip=region)
    text = sum(pymupdf.Rect(w[:4]).get_area() for w in words) / max(region.get_area(), 1)
    paths = sum(len(d["items"]) for d in page.get_drawings() if region.contains(pymupdf.Rect(d["rect"])))
    return text > 0.3 or (text > 0.15 and paths < 50)


def _continued(figures: list, doc) -> None:
    """A large uncaptioned drawing on a page without captions, followed by a captioned figure on
    the next page, is the first part of that figure (figures split across pages)."""
    captioned_pages = {f.page for f in figures if f.number}
    for f in figures:
        if f.number or f.page in captioned_pages:
            continue
        page = doc[f.page - 1]
        if pymupdf.Rect(f.bbox).get_area() < 0.2 * page.rect.get_area():
            continue
        nxt = [g for g in figures if g.page == f.page + 1 and g.number]
        if nxt:
            first = min(nxt, key=lambda g: g.bbox[1])
            f.caption, f.number = f"{first.caption} (part on page {f.page})", first.number


def _note_boxes(page) -> list[pymupdf.Rect]:
    """Shaded or framed text boxes (ADA "Advisory ...", BCA "Advisory to clause ...") that a
    figure's drawing cluster can touch: they are cut out of figure crops."""
    pw, out = page.rect.width, []
    cands = [pymupdf.Rect(it[1]) for d in page.get_drawings() for it in d.get("items", []) if it[0] == "re"] + _frames(page, bars=True)
    for r in cands:
        if r.width < 0.3 * pw or r.height < 15 or any(abs(r.y0 - o.y0) < 1 and abs(r.y1 - o.y1) < 1 for o in out):
            continue
        text = page.get_text(clip=r).strip()
        if text and not any(CAPTION.match(line) for line in text.splitlines()) and _is_text_box(page, r):
            out.append(r)
    return out


def _cut_notes(region: pymupdf.Rect, notes: list, own: pymupdf.Rect | None) -> pymupdf.Rect:
    for n in notes:
        if not region.intersects(n) or (own is not None and n.intersects(own)):
            continue
        if (n.y0 + n.y1) / 2 < (region.y0 + region.y1) / 2:
            region.y0 = max(region.y0, n.y1 + 3)
        else:
            region.y1 = min(region.y1, n.y0 - 3)
    return region


def _captions(page) -> list[tuple]:
    """Caption rectangles and texts, found per line: a text block often holds a figure's
    dimension labels and its caption together ("1800 min / Figure 2 / Minimum ...")."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        lines = [(pymupdf.Rect(l["bbox"]), "".join(sp["text"] for sp in l["spans"]).strip()) for l in b.get("lines", [])]
        lines = [x for x in lines if x[1]]
        for i, (r, t) in enumerate(lines):
            if i and not re.search(r"[.:;!?)]\s*$|^\(?[a-z0-9]\)", lines[i - 1][1]) and len(lines[i - 1][1]) > 40:
                continue  # "... as shown in Figure 43, Figure 44,\nFigure 45 and ...": a sentence, not a caption
            rest = "\n".join(x[1] for x in lines[i:])
            if CAPTION.match(rest) or TABLE_CAPTION.match(t):
                rect = pymupdf.Rect(r)
                for r2, _ in lines[i + 1 :]:
                    rect |= r2
                out.append((rect, " ".join(rest.split())))
                break
    # a caption's title is sometimes a separate text block right below "Figure 1008.3.2"
    all_lines = [(pymupdf.Rect(l["bbox"]), "".join(sp["text"] for sp in l["spans"]).strip()) for b in page.get_text("dict")["blocks"] for l in b.get("lines", [])]
    for k, (rect, text) in enumerate(out):
        grew = True
        while grew:
            grew = False
            for r, t in all_lines:
                if t and 0 <= r.y0 - rect.y1 < 0.6 * max(r.height, 6) and r.x0 < rect.x1 and r.x1 > rect.x0 and not rect.contains(r) and not CAPTION.match(t):
                    rect, text, grew = rect | r, f"{text} {t}", True
                    break
        out[k] = (rect, " ".join(text.split()))
    return out


def _clip_to_caption(region: pymupdf.Rect, own: pymupdf.Rect | None, captions) -> pymupdf.Rect:
    """Keep a figure region from spilling into a neighbouring figure's caption."""
    if own is None:
        return region
    for cr, _ in captions:
        if cr == own or min(region.x1, cr.x1) - max(region.x0, cr.x0) <= 0:
            continue
        mid = (cr.y0 + cr.y1) / 2
        if region.y0 < mid < own.y0:  # another figure's caption above ours: start below it
            region.y0 = max(region.y0, cr.y1 + 6)  # glyph descenders reach below the line box
        elif own.y1 < mid < region.y1:
            region.y1 = min(region.y1, cr.y0 - 4)
    return region


def extract_figures(pdf_path: str | Path, out_dir: str | Path, zoom: float = 2.5, min_area_frac: float = 0.01, progress=None,
                    engine: str = "pymupdf", layout_preset: str | None = None) -> dict:
    """engine: 'docling' (learned layout model, figacc.layout), 'pymupdf' (rules on vector drawings) or
    'auto' (Docling when installed, else rules). progress(stage, done, total, figures_so_far)."""
    report = progress or (lambda *a: None)
    used, warning, layout_pics = "pymupdf", "", None
    if engine in ("docling", "auto"):
        from . import layout

        if layout.available():
            try:
                pics = layout.detect_pictures(pdf_path, layout_preset or layout.DEFAULT_PRESET, progress=lambda d, t: report("layout", d, t, 0))
                layout_pics = {}
                for pic in pics:
                    layout_pics.setdefault(pic.page, []).append(pic)
                used = f"docling:{layout_preset or layout.DEFAULT_PRESET}"
            except Exception as e:  # model download or runtime failure: say so, use the rules
                if engine == "docling":
                    raise RuntimeError(f"Docling layout detection failed: {e}") from e
                warning = f"Docling failed ({e}); used the rule-based detector."
        elif engine == "docling":
            raise RuntimeError("Docling is not installed: pip install docling")
        else:
            warning = "Docling is not installed; used the rule-based detector."
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf_path)
    pages, figures = [], []
    n = len(doc)
    for pno, page in enumerate(doc, start=1):
        report("pages", pno - 1, n, len(figures))
        pages.append({"page": pno, "text": page.get_text()})
        parea = page.rect.width * page.rect.height
        captions = _captions(page)
        notes = _note_boxes(page)
        graphics, learned = [], []
        if layout_pics is not None:
            # learned layout: pictures with a linked caption are figures as they are; the others go
            # through the same caption matching as the rule-based clusters (multi-panel figures)
            for pic in layout_pics.get(pno, []):
                if pic.caption_bbox:
                    learned.append((pymupdf.Rect(pic.bbox), pic.caption, pymupdf.Rect(pic.caption_bbox)))
                else:
                    graphics.append(pymupdf.Rect(pic.bbox))
        else:
            try:
                graphics += [pymupdf.Rect(r) for r in page.cluster_drawings(x_tolerance=8, y_tolerance=8)]
            except Exception:
                pass
            graphics += [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
        # boxed figures (a frame around drawing + caption): the box is the figure
        boxed = []
        for f in sorted(_frames(page), key=lambda r: -r.width * r.height):  # outermost box first
            inside = [(cr, t) for cr, t in captions if f.contains(cr) and CAPTION.match(t)]
            if any(f.contains(b) for b, _ in boxed) or not inside:
                continue
            if len(inside) == 1:
                boxed.append((f, inside[0]))
            elif (parts := _split_stacked(f, inside)) is not None:
                boxed += parts
        if boxed:
            captions = [c for c in captions if not any(c is cap for _, cap in boxed)]
            graphics = [g for g in graphics if not any((g & f).get_area() > 0.5 * g.get_area() for f, _ in boxed)]
            learned = [x for x in learned if not any((x[0] & f).get_area() > 0.5 * x[0].get_area() for f, _ in boxed)]
        for rect, dcap, crect in learned:
            dcap = " ".join(dcap.split())
            dnum = _fig_number(dcap)
            # the same caption as found in the text lines (same figure number), so it is not reused
            mine = [c for c in captions if (c[0] & crect).get_area() > 0 and (not dnum or _fig_number(c[1]) == dnum) and not (TABLE_CAPTION.match(dcap) and CAPTION.match(c[1]))]
            caption = dcap if (CAPTION.match(dcap) or TABLE_CAPTION.match(dcap) or not mine) else mine[0][1]
            if TABLE_CAPTION.match(caption):
                continue
            captions = [c for c in captions if not any(c is m for m in mine)]
            region = _clip_to_caption(rect | crect, crect, captions)
            region = (region + (-6, -6, 6, 6)) & page.rect
            region = _cut_notes(region, notes, crect)
            if region.is_empty or region.width < 8 or region.height < 8:
                continue
            fid = f"p{pno}_f{len(figures) + 1}"
            page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=region).save(out_dir / f"{fid}.png")
            figures.append(Figure(fid, pno, caption, [round(v, 1) for v in region], f"{fid}.png", _fig_number(caption)))
        graphics = [g for g in _merge(graphics, 12) if min_area_frac * parea < g.width * g.height < 0.9 * parea]
        for f, (cr, caption) in boxed:
            region = (f + (-2, -2, 2, 2)) & page.rect
            fid = f"p{pno}_f{len(figures) + 1}"
            page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=region).save(out_dir / f"{fid}.png")
            figures.append(Figure(fid, pno, caption, [round(v, 1) for v in region], f"{fid}.png", _fig_number(caption)))
        if not graphics:
            continue

        # attach captions; graphics sharing one caption become one figure (multi-panel figures).
        # Layout-model pictures are tight around the drawing, so the caption may sit further below.
        max_gap = 150 if layout_pics is not None else 80
        groups: dict[int, list] = {}
        for g in graphics:
            best, best_d = None, 1e9
            inside = [ci for ci, (cr, t) in enumerate(captions) if g.contains(cr) and CAPTION.match(t)]
            if len(inside) == 1:  # caption drawn inside the graphic's own frame
                groups.setdefault(inside[0], []).append(g)
                continue
            if len(inside) > 1 and (parts := _split_stacked(g, [(captions[ci][0], ci) for ci in inside])) is not None:
                for rect, (_, ci) in parts:
                    groups.setdefault(ci, []).append(rect)
                continue
            for ci, (cr, _) in enumerate(captions):
                overlap = min(g.x1, cr.x1) - max(g.x0, cr.x0)
                if overlap <= 0:
                    continue
                d = cr.y0 - g.y1 if cr.y0 >= g.y1 - 5 else g.y0 - cr.y1 + 20  # prefer captions below
                if -5 <= d < max_gap and d < best_d:
                    best, best_d = ci, d
            groups.setdefault(best if best is not None else -1 - len(groups), []).append(g)

        # framed notes ("Advisory to clause ...") never join a figure
        for key in [k for k in groups if k < 0]:
            if _is_text_box(page, groups[key][0]):
                del groups[key]
        # side-by-side panels: an uncaptioned graphic in the same row as a captioned one joins it
        for key in [k for k in groups if k < 0]:
            g = groups[key][0]
            for k2, rects in list(groups.items()):
                if k2 < 0:
                    continue
                same_row = lambda r: min(g.y1, r.y1) - max(g.y0, r.y0) > 0.5 * min(g.height, r.height)  # noqa: E731
                near = lambda r: min(abs(g.x0 - r.x1), abs(r.x0 - g.x1)) < 0.25 * page.rect.width  # noqa: E731
                # or directly above it: the upper part of a tall figure, cut off from the rest
                above = lambda r: 0 <= r.y0 - g.y1 < 40 and min(g.x1, r.x1) - max(g.x0, r.x0) > 0.5 * min(g.width, r.width)  # noqa: E731
                if any((same_row(r) and near(r)) or above(r) for r in rects):
                    rects.append(g)
                    del groups[key]
                    break

        for key, rects in groups.items():
            region = pymupdf.Rect(rects[0])
            for r in rects[1:]:
                region |= r
            caption, own = "", None
            if key < 0 and _is_text_box(page, region):
                continue  # framed notes ("Advisory to clause ...") and ruled tables, not drawings
            if key >= 0:
                own, caption = captions[key]
                if TABLE_CAPTION.match(caption):
                    continue  # ruled tables are drawings too; they are not figures
                region |= own
                if (own.y0 + own.y1) / 2 > (region.y0 + region.y1) / 2:
                    region.y1 = min(region.y1, own.y1)  # caption closes the figure: drop what follows it
            region = (region + (-6, -6, 6, 6)) & page.rect
            region = _clip_to_caption(region, own, captions)
            region = _cut_notes(region, notes, own)
            if region.is_empty or region.width < 8 or region.height < 8:
                continue  # clipped away to nothing
            fid = f"p{pno}_f{len(figures) + 1}"
            fname = f"{fid}.png"
            page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=region).save(out_dir / fname)
            figures.append(Figure(fid, pno, caption or f"Unlabelled graphic on page {pno}", [round(v, 1) for v in region], fname, _fig_number(caption)))
    report("pages", n, n, len(figures))
    _continued(figures, doc)
    figs = [asdict(f) for f in figures]
    report("clauses", 0, 1, len(figs))
    sections = split_sections(pages)
    report("links", 0, 1, len(figs))
    link_figures(figs, sections)
    report("done", 1, 1, len(figs))
    return {"name": Path(pdf_path).name, "pages": pages, "sections": sections, "figures": figs, "engine": used, "warning": warning}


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


def _boilerplate(pages: list[dict]) -> set[str]:
    """Running headers and footers: lines (digits masked) found on at least 8% of pages."""
    if len(pages) < 8:
        return set()
    seen: dict[str, int] = {}
    for p in pages:
        for line in {re.sub(r"\d+", "#", l.strip()) for l in p["text"].splitlines() if l.strip()}:
            seen[line] = seen.get(line, 0) + 1
    return {k for k, n in seen.items() if n >= 0.08 * len(pages) and len(k) < 80}


def clean_clause_text(text: str, pages: list[dict]) -> str:
    """Drop running headers/footers, bare page numbers and figure captions from a clause's text."""
    bp = _boilerplate(pages)
    out, lines = [], text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        masked = re.sub(r"\d+", "#", line)
        if re.fullmatch(rf"(?i:fig(?:ure)?)\.?\s*{CLAUSE_ID}", line) or re.fullmatch(r"(?i:figure)\s+\d+", line):
            i += 2 if i + 1 < len(lines) and lines[i + 1].strip() and not re.match(r"^\s*[\d(]", lines[i + 1]) else 1
            continue  # a caption ("Figure 404.2.3" + title line): the figure is attached separately
        if masked in bp or re.fullmatch(r"\d{1,4}", line):
            i += 1
            continue
        out.append(lines[i])
        i += 1
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def find_clause(pages: list[dict], number: str, sections: list[dict] | None = None) -> str:
    """Text of a clause by its id (e.g. '404.2.3' or 'D3D14'), up to the next heading,
    without running headers, page numbers and figure captions."""
    secs = sections or split_sections(pages)
    for s in secs:
        if s["id"].lower() == number.lower():
            if len(s["text"]) - len(s["id"]) > 80:
                return clean_clause_text(s["text"], pages)
            # a heading only ("4.4.2 Clear Opening"): the clause is its sub-clauses
            kids = [c["text"] for c in secs if c["id"].lower().startswith(number.lower() + ".")]
            return clean_clause_text("\n\n".join([s["text"], *kids])[:8000], pages)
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


def debug_page(pdf_path: str | Path, page_no: int, out_png: str | Path, zoom: float = 1.5, engine: str = "pymupdf") -> dict:
    """Draw what the extractor sees on one page: captions (blue), drawing clusters (red),
    frame boxes (green) and the final figure crops (orange, thick). For reporting crop problems."""
    import tempfile

    doc = pymupdf.open(pdf_path)
    page = doc[page_no - 1]
    caps = _captions(page)
    try:
        clusters = [pymupdf.Rect(r) for r in page.cluster_drawings(x_tolerance=8, y_tolerance=8)]
    except Exception:
        clusters = []
    frames = _frames(page)
    single = pymupdf.open()
    single.insert_pdf(doc, from_page=page_no - 1, to_page=page_no - 1)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "one.pdf"
        single.save(tmp)
        figs = extract_figures(tmp, Path(td) / "f", engine=engine)["figures"]
    p = single[0]
    sh = p.new_shape()
    for color, rects, w in [((0, 0.3, 1), [c for c, _ in caps], 1), ((1, 0, 0), clusters, 0.8), ((0, 0.7, 0), frames, 1.5), ((1, 0.5, 0), [pymupdf.Rect(f["bbox"]) for f in figs], 2.5)]:
        for r in rects:
            sh.draw_rect(r)
            sh.finish(color=color, width=w)
    sh.commit()
    p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(out_png)
    return {
        "page": page_no,
        "captions": [[round(v) for v in c] + [t[:60]] for c, t in caps],
        "clusters": [[round(v) for v in r] for r in clusters],
        "frames": [[round(v) for v in r] for r in frames],
        "drawings": len(page.get_drawings()),
        "figures": [[round(v) for v in f["bbox"]] + [f["caption"][:40]] for f in figs],
    }


if __name__ == "__main__":  # python -m figacc.docs debug <pdf> <page>
    import json
    import sys

    if len(sys.argv) >= 4 and sys.argv[1] == "debug":
        out = Path(sys.argv[2]).with_name(f"debug_page{sys.argv[3]}.png")
        print(json.dumps(debug_page(sys.argv[2], int(sys.argv[3]), out, engine=sys.argv[4] if len(sys.argv) > 4 else "pymupdf"), indent=1))
        print("annotated page written to", out)
    else:
        print("usage: python -m figacc.docs debug <file.pdf> <page number> [pymupdf|docling]")
