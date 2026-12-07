import pymupdf

from figacc.docs import extract_figures, figures_for_clause, find_clause


def test_extract_vector_figure_and_clause(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((50, 60), "404.2.3 Clear Width. Door openings shall provide a clear width of 32 inches (815 mm) minimum.", fontsize=9)
    p.insert_text((50, 90), "404.2.4 Maneuvering Clearances. Minimum maneuvering clearances shall comply.", fontsize=9)
    sh = p.new_shape()
    sh.draw_rect((100, 150, 300, 300))
    sh.draw_line((100, 150), (200, 250))
    sh.finish(color=(0, 0, 0))
    sh.commit()
    p.insert_text((120, 320), "Figure 404.2.3 Clear Width of Doorways", fontsize=9)
    doc.save(tmp_path / "t.pdf")

    res = extract_figures(tmp_path / "t.pdf", tmp_path / "figs")
    assert len(res["figures"]) == 1 and res["figures"][0]["caption"].startswith("Figure 404.2.3")
    assert (tmp_path / "figs" / res["figures"][0]["file"]).exists()
    text = find_clause(res["pages"], "404.2.3")
    assert text.startswith("404.2.3") and "404.2.4" not in text
    assert figures_for_clause(res["figures"], "404.2.3")


def _figure(page, rect, caption):
    sh = page.new_shape()
    sh.draw_rect(rect)
    sh.draw_line(rect[:2], ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2))
    sh.finish(color=(0, 0, 0))
    sh.commit()
    page.insert_text((rect[0], rect[3] + 18), caption, fontsize=9)


def test_ncc_2022_style_links_and_tables(tmp_path):
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((50, 50), "D3D14 Goings and risers\n(1) A stairway must have goings and risers as shown in Figure D3D14a.", fontsize=9)
    _figure(p1, (80, 120, 300, 260), "Figure D3D14a: Measurement of going and riser")
    p1.insert_text((50, 330), "D3D15 Landings\n(1) Landings must comply with Table D3D15 and the details in Figure D3D14a.", fontsize=9)
    # a ruled table is also a drawing but must not become a figure
    sh = p1.new_shape()
    for y in range(380, 500, 20):
        sh.draw_line((80, y), (450, y))
    sh.draw_rect((80, 380, 450, 480))
    sh.finish(color=(0, 0, 0))
    sh.commit()
    p1.insert_text((80, 372), "Table D3D15 Landing dimensions", fontsize=9)
    p2 = doc.new_page()
    p2.insert_text((50, 50), "D3D16 Thresholds\nThe threshold must not exceed 20 mm.", fontsize=9)
    doc.save(tmp_path / "ncc.pdf")

    res = extract_figures(tmp_path / "ncc.pdf", tmp_path / "figs")
    ids = [s["id"] for s in res["sections"]]
    assert ids == ["D3D14", "D3D15", "D3D16"], ids
    assert len(res["figures"]) == 1, [f["caption"] for f in res["figures"]]
    f = res["figures"][0]
    assert f["number"] == "D3D14"
    assert [(l["clause"], l["how"]) for l in f["links"]] == [("D3D14", "caption"), ("D3D15", "reference")]
    assert "20 mm" in find_clause(res["pages"], "D3D16", res["sections"])


def test_ada_style_subfigure_links_to_parent(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((50, 50), "404.2.4 Maneuvering Clearances. Minimum maneuvering clearances at doors shall comply.", fontsize=9)
    p.insert_text((50, 70), "404.2.4.1 Swinging Doors and Gates. Swinging doors shall have clearances complying with Table 404.2.4.1.", fontsize=9)
    _figure(p, (80, 120, 300, 260), "Figure 404.2.4.1 Maneuvering Clearances at Manual Swinging Doors")
    doc.save(tmp_path / "ada.pdf")
    res = extract_figures(tmp_path / "ada.pdf", tmp_path / "figs")
    f = res["figures"][0]
    assert f["links"][0]["clause"] == "404.2.4.1"
    assert figures_for_clause(res["figures"], "404.2.4") == [f]


def _boxed(page, box, drawing, label, caption):
    """BCA style: a frame around drawing + caption, drawing touching the frame edges (dimension lines)."""
    sh = page.new_shape()
    sh.draw_rect(box)
    sh.draw_rect(drawing)
    sh.draw_line((drawing[0], drawing[3]), (drawing[0], box[3] - 2))  # extension line running down to the frame
    sh.finish(color=(0, 0, 0))
    sh.commit()
    page.insert_text((drawing[0], drawing[3] + 14), label, fontsize=8)
    page.insert_textbox(pymupdf.Rect(box[0] + 10, box[3] - 40, box[2] - 10, box[3] - 4), caption, fontsize=9, align=1)


def test_boxed_figures_do_not_bleed_into_each_other(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    _boxed(p, (20, 40, 575, 300), (150, 60, 450, 230), "1800 min", "Figure 2\nMinimum Clear Floor Space for Wheelchair to Turn Freely")
    _boxed(p, (20, 306, 575, 780), (150, 330, 450, 690), "Width 900", "Figure 3\nClear Floor Space to Accommodate a Single Wheelchair")
    doc.save(tmp_path / "b.pdf")
    figs = extract_figures(tmp_path / "b.pdf", tmp_path / "figs")["figures"]
    by = {f["number"]: f for f in figs if f["number"]}
    assert set(by) == {"2", "3"}
    assert by["3"]["bbox"][1] > 300  # figure 3 starts at its own frame, not inside figure 2
    assert by["2"]["bbox"][3] < 306


def _hard_boxed(page, box, drawing, text_block):
    """Frame drawn as four separate lines; the caption shares one text block with drawing labels."""
    x0, y0, x1, y1 = box
    for a, b in [((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))]:
        sh = page.new_shape()
        sh.draw_line(a, b)
        sh.finish(color=(0, 0, 0))
        sh.commit()
    sh = page.new_shape()
    sh.draw_rect(drawing)
    sh.draw_line((drawing[0], drawing[3]), (drawing[0], y1 - 2))
    sh.finish(color=(0, 0, 0), dashes="[3] 0")
    sh.commit()
    page.insert_textbox(pymupdf.Rect(x0 + 10, drawing[3] + 4, x1 - 10, y1 - 4), text_block, fontsize=9, align=1)


def test_boxed_figures_drawn_with_lines_and_merged_text_blocks(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    _hard_boxed(p, (20, 40, 575, 300), (150, 60, 450, 220), "1800 min\nFigure 2\nMinimum Clear Floor Space for Wheelchair to Turn Freely")
    _hard_boxed(p, (20, 316, 575, 790), (150, 330, 450, 660), "(c) Clear floor space\n(d) Confined space\nFigure 3\nClear Floor Space to Accommodate a Single Wheelchair")
    doc.save(tmp_path / "h.pdf")
    figs = extract_figures(tmp_path / "h.pdf", tmp_path / "figs")["figures"]
    by = {f["number"]: f for f in figs if f["number"]}
    assert set(by) == {"2", "3"}, [f["caption"] for f in figs]
    assert by["3"]["bbox"][1] > 306 and by["3"]["bbox"][3] > 780  # own frame, caption included
    assert by["2"]["bbox"][3] < 316
    assert by["3"]["caption"].startswith("Figure 3 Clear Floor")
    assert len(figs) == 2  # the frames are not reported again as unlabelled graphics
    assert by["2"]["bbox"][1] <= 40 and by["3"]["bbox"][3] >= 790  # whole box, labels outside the drawing included


def test_docling_engine_mapping(tmp_path, monkeypatch):
    """Layout-model pictures (stubbed: no model weights in CI) become figures with their captions."""
    from figacc import layout

    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((60, 60), "4.2.1 Clear width. See Figure 7 and Figure 8.", fontsize=9)
    p.insert_text((100, 360), "Figure 7 Door clear width", fontsize=9)
    p.insert_text((100, 660), "Figure 8 Turning space", fontsize=9)
    p.insert_text((100, 790), "Table 2 Widths", fontsize=9)
    doc.save(tmp_path / "d.pdf")
    pics = [
        layout.Picture(1, (100, 100, 400, 340), "Figure 7 Door clear width", (100, 350, 300, 365)),
        layout.Picture(1, (100, 400, 240, 560)),  # two panels of figure 8, no caption linked
        layout.Picture(1, (260, 400, 400, 560)),
        layout.Picture(1, (100, 690, 400, 775), "Table 2 Widths", (100, 781, 300, 795)),
    ]
    monkeypatch.setattr(layout, "available", lambda: True)
    monkeypatch.setattr(layout, "detect_pictures", lambda *a, **k: pics)
    res = extract_figures(tmp_path / "d.pdf", tmp_path / "f", engine="docling")
    assert res["engine"].startswith("docling")
    by = {f["number"]: f for f in res["figures"] if f["number"]}
    assert set(by) == {"7", "8"}
    assert by["7"]["bbox"][3] >= 365  # caption included in the crop
    assert by["8"]["bbox"][0] <= 100 and by["8"]["bbox"][2] >= 400  # both panels in one figure
    assert not any(f["caption"].startswith("Table") for f in res["figures"])


def test_merge_keeps_every_rect():
    from figacc.docs import _merge

    out = _merge([pymupdf.Rect(0, 0, 10, 10), pymupdf.Rect(12, 0, 20, 10), pymupdf.Rect(0, 30, 10, 40), pymupdf.Rect(100, 100, 110, 110)], 5)
    assert sorted(tuple(r) for r in out) == [(0, 0, 20, 10), (0, 30, 10, 40), (100, 100, 110, 110)]


import json as _json  # noqa: E402
import re as _re  # noqa: E402
from pathlib import Path as _P  # noqa: E402

import pytest  # noqa: E402

SRC = _P(__file__).resolve().parents[1] / "regulations" / "sources"


@pytest.mark.parametrize("name,expected", [("bca-coa2025.pdf", 81), ("ADA-Standards.pdf", 134)])
def test_real_code_books(tmp_path, name, expected):
    """Every figure caption in the two code books gets a crop, and no crop runs into another caption
    or into an advisory / note box."""
    pdf = SRC / name
    if not pdf.exists():
        pytest.skip("source PDF not in the repository")
    res = extract_figures(pdf, tmp_path / "f")
    numbers = {f["number"] for f in res["figures"] if f["number"]}
    in_text = set(_re.findall(r"(?m)^\s*Figure\s+(\d+(?:\.\d+)*)\s*$", "\n".join(p["text"] for p in res["pages"])))
    assert len(numbers) == expected and in_text <= numbers
    doc = pymupdf.open(pdf)
    for f in res["figures"]:
        if not f["number"]:
            continue
        clip = pymupdf.Rect(f["bbox"])
        text = doc[f["page"] - 1].get_text(clip=clip)
        others = {m for m in _re.findall(r"(?m)^\s*Figure\s+(\d+(?:\.\d+)*)\s*$", text)} - {f["number"]}
        assert not others, (f["caption"], others)
        assert "Advisory" not in text and "Note to Reader" not in text, f["caption"]  # note boxes cut away
