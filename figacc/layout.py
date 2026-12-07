"""Learned layout detection with Docling (IBM): finds picture regions and their captions.

Docling runs an object-detection layout model on every page. The default preset here is
``layout_egret_xlarge``, the most accurate of Docling's layout models (Livathinos et al. 2025,
"Advanced Layout Analysis Models for Docling", arXiv:2509.11720); ``layout_heron_default`` is
much faster on a CPU. Model weights download from Hugging Face on first use.

Docling is optional: without it, ``figacc.docs`` falls back to its rule-based PyMuPDF detector.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

LAYOUT_PRESETS = {
    "layout_egret_xlarge": "Docling Egret XLarge (most accurate, slow on CPU)",
    "layout_egret_large": "Docling Egret Large",
    "layout_heron_default": "Docling Heron (fast)",
}
DEFAULT_PRESET = "layout_egret_xlarge"
_CONVERTERS: dict = {}


@dataclass
class Picture:
    page: int  # 1-based
    bbox: tuple  # (x0, y0, x1, y1) in PDF points, top-left origin (same as PyMuPDF)
    caption: str = ""
    caption_bbox: tuple | None = None
    label: str = "picture"


def available() -> bool:
    try:
        import docling  # noqa: F401
    except Exception:
        return False
    return True


def _converter(preset: str, ocr: bool):
    key = (preset, ocr)
    if key not in _CONVERTERS:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import LayoutObjectDetectionOptions, PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption

        opts = PdfPipelineOptions(
            do_ocr=ocr,  # code books are born-digital; turn on for scans
            do_table_structure=False,  # tables are skipped, only their boxes matter
            generate_picture_images=False,  # crops are rendered with PyMuPDF (sharper, with caption)
        )
        opts.layout_options = LayoutObjectDetectionOptions.from_preset(preset)
        _CONVERTERS[key] = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
    return _CONVERTERS[key]


def pictures_from_document(doc) -> list[Picture]:
    """Pictures (and charts) of a DoclingDocument, with their linked captions, in top-left coordinates."""
    out = []
    for pic in doc.pictures:
        if not pic.prov:
            continue
        prov = pic.prov[0]
        h = doc.pages[prov.page_no].size.height
        bb = prov.bbox.to_top_left_origin(h).as_tuple()
        cap_text, cap_bb = pic.caption_text(doc).strip(), None
        for ref in pic.captions:
            item = ref.resolve(doc)
            for p in item.prov or []:
                if p.page_no == prov.page_no:
                    c = p.bbox.to_top_left_origin(h).as_tuple()
                    cap_bb = c if cap_bb is None else (min(cap_bb[0], c[0]), min(cap_bb[1], c[1]), max(cap_bb[2], c[2]), max(cap_bb[3], c[3]))
        out.append(Picture(prov.page_no, tuple(round(v, 2) for v in bb), cap_text, cap_bb, str(pic.label)))
    return out


def detect_pictures(pdf_path: str | Path, preset: str = DEFAULT_PRESET, ocr: bool = False, progress=None) -> list[Picture]:
    """Run Docling's layout model over the PDF. progress(done_pages, total_pages) per page."""
    from docling.datamodel.progress import PageCompletedProgress

    def cb(ev):
        if progress and isinstance(ev, PageCompletedProgress):
            progress(ev.completed_pages, ev.total_pages)

    try:
        res = _converter(preset, ocr).convert(str(pdf_path), progress_callback=cb)
    except TypeError:  # older Docling without progress callbacks
        res = _converter(preset, ocr).convert(str(pdf_path))
    return pictures_from_document(res.document)
