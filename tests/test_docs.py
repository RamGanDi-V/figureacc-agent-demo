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
