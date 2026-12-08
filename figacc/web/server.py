"""Local web app for the demo.

    python -m figacc.web            # then open http://127.0.0.1:8000

Runs on your own machine only (binds to 127.0.0.1). API keys come from .env, or from the
key field in the page, which is kept in memory for that one run and never written to disk.
"""

from __future__ import annotations

import filecmp
import hashlib
import inspect
import mimetypes
import json
import os
import shutil
import threading
import time
import traceback
import uuid
from dataclasses import asdict
from pathlib import Path

import yaml
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import atomic, experiment
from ..agent import run_agent
from ..docs import extract_figures, figures_for_clause, find_clause
from ..graph import RuleGraph, Trace, execute_node
from ..tools import ToolError
from ..llm import fetch_openrouter_models, make_backend, openrouter_vision_tool_models  # noqa: F401
from ..inspect_ifc import element_properties, spatial_tree
from ..model import Model
from ..report import _jsonable
from ..stats import load_records, tool_stats
from ..layout import DEFAULT_PRESET, LAYOUT_PRESETS, available as _docling_ok
from ..tools import REGISTRY
from ..snapshot import render as render_snapshot
from ..visual import list_runs as list_visual_runs, run_visual

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "webdata"
PRESETS = ROOT / "regulations"
SAMPLES = ROOT / "samples"
REFERENCE = ROOT / "rules" / "reference"
SHOWCASE = ROOT / "showcase"  # stored pilot runs for the demo (experiments/build_showcase.py)

app = FastAPI(title="FigureACC demo")
# Windows registries often lack these; a wrong MIME type breaks ES modules and wasm streaming.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("application/wasm", ".wasm")
VENDOR_WEB = Path(__file__).parent / "vendor"
app.mount("/vendor", StaticFiles(directory=VENDOR_WEB), name="vendor")
IMPORTMAP = json.dumps({"imports": {
    "three": "/vendor/three/three.module.min.js",
    "three/orbit": "/vendor/three/addons/controls/OrbitControls.js",
    "three/addons/": "/vendor/three/addons/",
    "three/examples/jsm/": "/vendor/three/addons/",
    "fragments": "/vendor/fragments.bundle.mjs",
}})
MODELS: dict[str, Model] = {}
DOCS: dict[str, dict] = {}
JOBS: dict[str, dict] = {}
DOC_JOBS: dict[str, dict] = {}
MESH_PROGRESS: dict[str, tuple] = {}


def _model(mid: str) -> Model:
    if mid not in MODELS:
        path = DATA / "models" / f"{mid}.ifc"
        if not path.exists():
            raise HTTPException(404, "Model not found. Load it again.")
        MODELS[mid] = Model(str(path))
    return MODELS[mid]


def _model_info(mid: str, name: str) -> dict:
    m = _model(mid)
    return {"id": mid, "name": name, "schema": m.ifc.schema, "summary": m.summary()}


# ----------------------------------------------------------------------------- page + config


@app.get("/", response_class=HTMLResponse)
def index():
    page = (Path(__file__).parent / "index.html").read_text(encoding="utf-8")
    return page.replace("__IMPORTMAP__", IMPORTMAP)


@app.get("/api/config")
def config():
    presets = []
    for f in sorted(PRESETS.glob("*/clauses.yaml")):
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        for cid, c in data.items():
            figs = [
                {"source": "preset", "file": f"{f.parent.name}/figures/{x['file']}", "caption": x["caption"], "available": (f.parent / "figures" / x["file"]).exists()}
                for x in c.get("figures", [])
            ]
            presets.append(
                {
                    "id": cid,
                    "title": c["title"],
                    "text": c["text"].strip(),
                    "variants": {k: v.strip() for k, v in c.items() if k.startswith("text") and isinstance(v, str)},
                    "figures": figs,
                    "reference": (REFERENCE / f"{cid}.rule.json").exists(),
                }
            )
    return {
        "keys": {"anthropic": bool(os.environ.get("ANTHROPIC_API_KEY")), "openrouter": bool(os.environ.get("OPENROUTER_API_KEY"))},
        "openrouter_model": os.environ.get("OPENROUTER_MODEL", ""),
        "layout": {"docling": _docling_ok(), "presets": LAYOUT_PRESETS, "default": DEFAULT_PRESET},
        "samples": [p.name for p in sorted(SAMPLES.glob("*.ifc"))],
        "presets": presets,
    }


@app.get("/api/tools")
def tools():
    out = []
    for t in REGISTRY.values():
        try:
            src = inspect.getsource(t.fn)
        except OSError:
            src = ""
        out.append({"name": t.name, "stage": t.stage, "output": t.output, "description": t.description, "parameters": t.parameters, "node_inputs": t.node_inputs, "accepts": t.accepts, "out_kind": t.out_kind, "source": src})
    return out


# ----------------------------------------------------------------------------- models


@app.post("/api/models")
async def upload_model(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".ifc"):
        raise HTTPException(400, "Upload an .ifc file.")
    (DATA / "models").mkdir(parents=True, exist_ok=True)
    # id = content hash, so uploading the same file again reuses its converted .frag (no second conversion)
    tmp = DATA / "models" / f"upload-{uuid.uuid4().hex}.part"
    h = hashlib.sha1()
    with open(tmp, "wb") as fh:
        while chunk := file.file.read(1 << 20):
            h.update(chunk)
            fh.write(chunk)
    mid = h.hexdigest()[:12]
    dst = DATA / "models" / f"{mid}.ifc"
    if dst.exists():
        tmp.unlink()
    else:
        tmp.replace(dst)
    try:
        return _model_info(mid, file.filename)
    except Exception as e:
        raise HTTPException(400, f"Could not read IFC: {e}") from e


@app.post("/api/models/sample/{name}")
def load_sample(name: str):
    src = SAMPLES / Path(name).name
    if not src.exists():
        raise HTTPException(404, "No such sample.")
    mid = "sample-" + src.stem
    (DATA / "models").mkdir(parents=True, exist_ok=True)
    dst = DATA / "models" / f"{mid}.ifc"
    if not (dst.exists() and filecmp.cmp(src, dst, shallow=False)):
        shutil.copy(src, dst)  # unchanged samples keep their mtime, so the cached .frag stays valid
        MODELS.pop(mid, None)
    return _model_info(mid, src.name)


@app.get("/api/models/{mid}/meshes")
def meshes(mid: str):
    m = _model(mid)

    def report(done, total):
        MESH_PROGRESS[mid] = (done, total)

    try:
        # JSONResponse skips FastAPI's per-value jsonable_encoder pass, which is slow on big vertex lists
        return JSONResponse(m.mesh_payload(progress=report))
    finally:
        MESH_PROGRESS.pop(mid, None)


@app.get("/api/models/{mid}/elements")
def model_elements(mid: str):
    """Element list for the viewer (no geometry: the browser tessellates the IFC itself)."""
    m = _model(mid)
    return [m.describe(el.id()) for el in m.ifc.by_type("IfcProduct")
            if not el.is_a("IfcOpeningElement") and getattr(el, "Representation", None) is not None]


@app.get("/api/models/{mid}/ifc")
def model_ifc(mid: str):
    path = DATA / "models" / f"{mid}.ifc"
    if not path.exists():
        raise HTTPException(404, "Model not found. Load it again.")
    return FileResponse(path, media_type="application/octet-stream")


def _frag_path(mid: str) -> Path:
    ifc = DATA / "models" / f"{mid}.ifc"
    if not ifc.exists():
        raise HTTPException(404, "Model not found. Load it again.")
    return ifc.with_suffix(".frag")


@app.get("/api/models/{mid}/frag")
def model_frag(mid: str):
    """Fragments file converted earlier by the browser, if it is newer than the IFC."""
    p = _frag_path(mid)
    if not p.exists() or p.stat().st_mtime < p.with_suffix(".ifc").stat().st_mtime:
        raise HTTPException(404, "Not converted yet.")
    return FileResponse(p, media_type="application/octet-stream")


@app.put("/api/models/{mid}/frag")
async def save_frag(mid: str, request: Request):
    p = _frag_path(mid)
    body = await request.body()
    if not body or len(body) > 2_000_000_000:
        raise HTTPException(400, "Empty or too large.")
    p.write_bytes(body)
    return {"bytes": len(body)}


@app.get("/api/models/{mid}/progress")
def mesh_progress(mid: str):
    done, total = MESH_PROGRESS.get(mid, (0, 0))
    return {"done": done, "total": total}


_OR_CACHE: dict = {}
@app.get("/api/openrouter/models")
def openrouter_models():
    if time.time() - _OR_CACHE.get("t", 0) > 3600:
        try:
            _OR_CACHE.update(t=time.time(), models=fetch_openrouter_models())
        except Exception as e:
            raise HTTPException(502, f"Could not fetch the OpenRouter model list: {e}")
    return _OR_CACHE["models"]


@app.get("/api/models/{mid}/tree")
def model_tree(mid: str):
    return spatial_tree(_model(mid))


@app.get("/api/models/{mid}/elements/{eid}")
def model_element(mid: str, eid: int):
    m = _model(mid)
    try:
        m.element(eid)
    except Exception:
        raise HTTPException(404, f"No element #{eid}.")
    return _jsonable(element_properties(m, eid))


# ----------------------------------------------------------------------------- regulation documents


SOURCES = PRESETS / "sources"  # code books kept in the repository


@app.get("/api/sources")
def sources():
    """Regulation PDFs in regulations/sources, ready to process without an upload."""
    return [{"name": p.name, "mb": round(p.stat().st_size / 1e6, 1), "processed": (DATA / "docs" / _source_id(p.name, "pymupdf") / "index.json").exists()} for p in sorted(SOURCES.glob("*.pdf"))]


def _source_id(name: str, engine: str, preset: str = "") -> str:
    return "src-" + "".join(c if c.isalnum() else "-" for c in Path(name).stem.lower()) + f"-{engine}{'-' + preset if preset else ''}"


def _start_doc_job(did: str, pdf: Path, name: str, engine: str, preset: str) -> dict:
    d = DATA / "docs" / did
    job = DOC_JOBS[did] = {"stage": "queued", "done": 0, "total": 0, "figures": 0, "t0": time.time(), "finished": False, "error": None, "result": None}

    def summary(res):
        return {"id": did, "name": name, "pages": len(res["pages"]), "sections": len(res["sections"]), "figures": res["figures"], "seconds": round(time.time() - job["t0"], 1), "engine": res.get("engine"), "warning": res.get("warning")}

    idx = d / "index.json"
    if did.startswith("src-") and idx.exists() and idx.stat().st_mtime > pdf.stat().st_mtime:  # cached
        res = DOCS[did] = json.loads(idx.read_text(encoding="utf-8"))
        job.update(stage="done", finished=True, result=summary(res))
        return job

    def work():
        def report(stage, done, total, nfig):
            if stage == "layout":
                job["layout"] = True
            job.update(stage=stage, done=done, total=total, figures=nfig)

        try:
            res = extract_figures(pdf, d / "figures", progress=report, engine=engine, layout_preset=preset or None)
            res["name"] = name
            DOCS[did] = res
            idx.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
            job["result"] = summary(res)
        except Exception as e:  # shown on the page
            job["error"] = f"Could not process the PDF: {e}"
        finally:
            job["finished"] = True

    threading.Thread(target=work, daemon=True).start()
    return job


@app.post("/api/docs/source/{name}")
def process_source(name: str, engine: str = "pymupdf", preset: str = ""):
    pdf = SOURCES / Path(name).name
    if not pdf.exists() or pdf.suffix.lower() != ".pdf":
        raise HTTPException(404, "No such PDF in regulations/sources.")
    did = _source_id(pdf.name, engine, preset)
    (DATA / "docs" / did).mkdir(parents=True, exist_ok=True)
    _start_doc_job(did, pdf, pdf.name, engine, preset)
    return {"id": did, "job": True}


@app.get("/api/docs/{did}/sections")
def doc_sections(did: str):
    d = _doc(did)
    counts: dict[str, int] = {}
    for f in d["figures"]:
        for link in f.get("links", []):
            counts[link["clause"]] = counts.get(link["clause"], 0) + 1
    return [{"id": s["id"], "title": s["title"], "page": s["page"], "figures": counts.get(s["id"], 0)} for s in d["sections"]]


@app.get("/api/docs/{did}/page/{pno}")
def doc_page(did: str, pno: int, hl: str = ""):
    """A page as PNG with the detected figure boxes drawn on it (the highlighted one in blue)."""
    import pymupdf

    d = _doc(did)
    src = DATA / "docs" / Path(did).name / "source.pdf"
    if not src.exists() and did.startswith("src-"):
        src = next((p for p in SOURCES.glob("*.pdf") if did.startswith(_source_id(p.name, ""))), src)
    if not src.exists():
        raise HTTPException(404, "Source PDF not found.")
    doc = pymupdf.open(src)
    if not 1 <= pno <= len(doc):
        raise HTTPException(404, "No such page.")
    page = doc[pno - 1]
    for f in d["figures"]:
        if f["page"] == pno:
            on = f["id"] == hl
            page.draw_rect(pymupdf.Rect(f["bbox"]), color=(0.11, 0.3, 0.85) if on else (0.85, 0.55, 0.1), width=2.5 if on else 1)
    from fastapi.responses import Response

    return Response(page.get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6)).tobytes("png"), media_type="image/png")


@app.post("/api/docs")
async def upload_doc(file: UploadFile = File(...), engine: str = Form("pymupdf"), preset: str = Form("")):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Upload a PDF.")
    did = uuid.uuid4().hex[:10]
    d = DATA / "docs" / did
    d.mkdir(parents=True, exist_ok=True)
    pdf = d / "source.pdf"
    with open(pdf, "wb") as fh:
        shutil.copyfileobj(file.file, fh)
    _start_doc_job(did, pdf, file.filename, engine, preset)
    return {"id": did, "job": True}


@app.get("/api/docs/{did}/progress")
def doc_progress(did: str):
    job = DOC_JOBS.get(did)
    if job is None:
        raise HTTPException(404, "No such document job.")
    el = time.time() - job["t0"]
    frac = job["done"] / job["total"] if job["total"] else 0.0
    if job.get("layout"):  # the layout model takes ~90% of the time; the PyMuPDF pass the rest
        frac = 0.9 * frac if job["stage"] == "layout" else 0.9 + 0.1 * frac
    if job["stage"] in ("clauses", "links", "done"):
        frac = 1.0
    eta = round(el / frac - el) if 0.05 < frac < 1 else None
    out = {k: job[k] for k in ("stage", "done", "total", "figures", "finished", "error")}
    out.update(fraction=round(frac, 3), elapsed=round(el, 1), eta=eta)
    if job["finished"] and job["result"]:
        out["result"] = job["result"]
    return out


def _doc(did: str) -> dict:
    if did not in DOCS:
        idx = DATA / "docs" / did / "index.json"
        if not idx.exists():
            raise HTTPException(404, "Document not found.")
        DOCS[did] = json.loads(idx.read_text(encoding="utf-8"))
    return DOCS[did]


@app.get("/api/docs/{did}/clause")
def clause(did: str, number: str):
    d = _doc(did)
    n = number.strip()
    sec = next((s for s in d.get("sections", []) if s["id"].lower() == n.lower()), None)
    return {
        "id": sec["id"] if sec else n,
        "title": sec["title"] if sec else "",
        "text": find_clause(d["pages"], n, d.get("sections")),
        "figures": [f["id"] for f in figures_for_clause(d["figures"], sec["id"] if sec else n)],
    }


@app.get("/api/figure")
def figure(source: str, file: str, doc: str | None = None):
    if source == "doc":
        path = DATA / "docs" / Path(doc or "").name / "figures" / Path(file).name
    else:
        path = (PRESETS / file).resolve()
        if PRESETS.resolve() not in path.parents:
            raise HTTPException(400, "Bad path.")
    if not path.exists():
        raise HTTPException(404, "Figure not found.")
    return FileResponse(path)


@app.post("/api/figures/upload")
async def upload_figure(file: UploadFile = File(...)):
    """A single figure image, for when the figure is not in an uploaded PDF."""
    if Path(file.filename).suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
        raise HTTPException(400, "Upload an image.")
    did = "img-" + uuid.uuid4().hex[:8]
    d = DATA / "docs" / did / "figures"
    d.mkdir(parents=True, exist_ok=True)
    name = "figure" + Path(file.filename).suffix.lower()
    with open(d / name, "wb") as fh:
        shutil.copyfileobj(file.file, fh)
    return {"source": "doc", "doc": did, "file": name, "caption": Path(file.filename).stem}


def _figure_path(f: dict) -> Path:
    if f["source"] == "doc":
        return DATA / "docs" / Path(f["doc"]).name / "figures" / Path(f["file"]).name
    return PRESETS / f["file"]


# ----------------------------------------------------------------------------- runs


class RunRequest(BaseModel):
    model_id: str
    clause_id: str
    title: str = ""
    text: str
    figures: list[dict] = []
    use_figures: bool = True
    inputs: str | None = None  # "text+figure" | "text" | "figure" (modality ablation)
    backend: str = "anthropic"
    mode: str = "interactive"  # or "oneshot" (ablation: plan the whole composition blind)
    api_key: str | None = None
    max_steps: int = 25


def _event(job: dict, ev: dict):
    ev["t"] = round(time.time() - job["t0"], 2)
    job["events"].append(ev)


def _run_job(job: dict, req: RunRequest):
    try:
        model = _model(req.model_id)
        clause = {
            "id": req.clause_id,
            "title": req.title or req.clause_id,
            "text": req.text,
            "figures": [{"caption": f.get("caption", "")} for f in req.figures],
            "figure_paths": [_figure_path(f) for f in req.figures],
        }
        if (req.inputs or "") == "figure" and not req.figures:
            raise RuntimeError("Figure-only needs at least one figure selected in step 2 or 3.")
        provider = req.backend.split(":")[0]
        env = {"anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY"}.get(provider)
        if env and not (req.api_key or os.environ.get(env)):
            raise RuntimeError(f"No {provider} API key. Add {env} to .env and restart, or paste a key in the API key field.")
        backend = make_backend(req.backend, api_key=req.api_key or None)
        run = run_agent(model, clause, backend, use_figures=req.use_figures, inputs=req.inputs, max_steps=req.max_steps, mode=req.mode, log=lambda *_: None, on_event=lambda e: _event(job, _jsonable(e)))
        rule = run.graph.prune()
        out = DATA / "runs" / job["id"]
        out.mkdir(parents=True, exist_ok=True)
        rule.save(out / f"{req.clause_id}.rule.json")
        (out / "transcript.json").write_text(json.dumps({"transcript": run.transcript, "usage": run.usage}, ensure_ascii=False, default=str), encoding="utf-8")
        tokens = {k: sum((u.get(k) or 0) for u in run.usage) for k in ("input_tokens", "output_tokens")}
        _record_run(job, req, run.graph.to_json(), [n.id for n in rule.nodes], ok=True, tokens=tokens)
        _event(job, {"type": "done", "graph": run.graph.to_json(), "rule_stats": rule.provenance_stats(), "kept": [n.id for n in rule.nodes], "limitations": run.limitations, "usage": tokens})
    except Exception as e:  # report every failure to the page
        nodes = [ev["node"] for ev in job["events"] if ev.get("type") in ("node", "planned")]
        if nodes:
            _record_run(job, req, {"clause_id": req.clause_id, "nodes": nodes, "outputs": [], "meta": {"mode": req.mode, "inputs": req.inputs}}, [], ok=False, failure=str(e))
        _event(job, {"type": "error", "message": str(e), "trace": traceback.format_exc()[-1500:]})
    finally:
        job["finished"] = True


def _record_run(job: dict, req: "RunRequest", graph: dict, kept: list, ok: bool, **extra):
    """One line of history per agent run, for the tool statistics (no API key, no figures)."""
    out = DATA / "runs" / job["id"]
    out.mkdir(parents=True, exist_ok=True)
    errors = {ev["node"]["id"]: ev["error"] for ev in job["events"] if ev.get("type") == "node" and ev.get("error")}
    rec = {
        "source": "agent", "id": job["id"], "time": time.strftime("%Y-%m-%d %H:%M:%S"), "clause": req.clause_id,
        "model": req.backend, "inputs": req.inputs or ("text+figure" if req.use_figures else "text"), "mode": req.mode,
        "ok": ok, "graph": graph, "kept": kept, "errors": errors, **extra,
    }
    (out / "run.json").write_text(json.dumps(_jsonable(rec), ensure_ascii=False), encoding="utf-8")


@app.get("/api/tools/stats")
def tools_stats(source: str = "agent", model: str = "", inputs: str = ""):
    recs = load_records(DATA / "runs", ROOT / "rules" / "reference", ROOT / "runs")
    all_models = sorted({r.get("model") or "?" for r in recs if r["source"] != "reference"})
    if source != "all":
        recs = [r for r in recs if r["source"] == source]
    if model:
        recs = [r for r in recs if r.get("model") == model]
    if inputs:
        recs = [r for r in recs if r.get("inputs") == inputs]
    out = tool_stats(recs)
    out["available_models"] = all_models
    out["recent"] = [{k: r.get(k) for k in ("id", "time", "clause", "model", "inputs", "mode", "ok", "failure")} | {"rule": [n["tool"] for n in r["graph"].get("nodes", []) if n["id"] in set(r.get("kept") or [])]} for r in recs if r["source"] == "agent"][-15:][::-1]
    return out


@app.post("/api/runs")
def start_run(req: RunRequest):
    jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    job = {"id": jid, "events": [], "finished": False, "t0": time.time()}
    JOBS[jid] = job
    threading.Thread(target=_run_job, args=(job, req), daemon=True).start()
    return {"id": jid}


@app.get("/api/runs/{jid}/events")
def events(jid: str):
    job = JOBS.get(jid)
    if not job:
        raise HTTPException(404, "No such run.")

    def stream():
        i, idle = 0, 0.0
        while True:
            evs = job["events"]
            while i < len(evs):
                yield f"data: {json.dumps(evs[i], ensure_ascii=False)}\n\n"
                i += 1
            if job.get("finished") and i >= len(job["events"]):
                break
            time.sleep(0.3)
            idle += 0.3
            if idle > 15:
                idle = 0.0
                yield ": keep-alive\n\n"
        yield "event: end\ndata: {}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/api/runs/{jid}/rule")
def rule_file(jid: str):
    files = list((DATA / "runs" / Path(jid).name).glob("*.rule.json"))
    if not files:
        raise HTTPException(404, "No rule saved for this run.")
    return FileResponse(files[0], filename=files[0].name)


class AtomicDraftRequest(BaseModel):
    doc: str  # document name, e.g. ADA-Standards.pdf
    clause_id: str
    title: str = ""
    text: str
    figures: list[dict] = []
    backend: str = "openrouter"
    api_key: str | None = None


@app.get("/api/atomic/meta")
def atomic_meta():
    return {"roles": atomic.ROLES, "slots": atomic.SLOTS, "operators": atomic.OPERATORS,
            "adcc": atomic.ADCC, "rule_codes": atomic.RULE_CODES, "sentence_tags": atomic.SENTENCE_TAGS}


@app.get("/api/atomic/summary")
def atomic_summary(doc: str):
    """ADCC counts over all clauses of one document that have atomic rules."""
    return atomic.doc_summary(doc)


@app.post("/api/atomic/split")
def atomic_split(body: dict):
    return atomic.split_sentences(str(body.get("text", "")))


@app.get("/api/atomic")
def atomic_list():
    return atomic.list_all()


@app.get("/api/atomic/rule")
def atomic_get(doc: str, clause: str):
    return atomic.load(doc, clause) or {}


@app.post("/api/atomic/draft")
def atomic_draft(req: AtomicDraftRequest):
    """One model call: split the clause into atomic rules and pair figures. Not saved until confirmed."""
    figs = [{"id": f.get("id") or f.get("file"), "caption": f.get("caption", ""), "path": _figure_path(f)} for f in req.figures]
    try:
        backend = make_backend(req.backend, api_key=req.api_key)
        data = atomic.draft(backend, {"id": req.clause_id, "title": req.title, "text": req.text}, figs)
    except Exception as e:  # key missing, network, model errors: shown on the page
        raise HTTPException(502, f"Draft failed: {e}") from e
    data["made_by"] = {"backend": req.backend.split(":")[0], "model": getattr(backend, "model", None)}
    data["status"] = "draft"
    return data


class AtomicSaveRequest(BaseModel):
    doc: str
    clause_id: str
    data: dict


@app.post("/api/atomic/save")
def atomic_save(req: AtomicSaveRequest):
    text = req.data.get("clause_text", "")
    data = atomic.check(dict(req.data), text, req.data.get("figures_available", [])) if text else req.data
    p = atomic.save(req.doc, req.clause_id, data)
    return {"file": str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p), **atomic.load(req.doc, req.clause_id)}


# ----------------------------------------------------------------------------- experiments

EXP_JOBS: dict[str, dict] = {}


class ReferenceSave(BaseModel):
    key: str  # 'ADA-404.2.3' or '<doc>__<clause>#<atom>'
    graph: dict
    overwrite: bool = False


@app.post("/api/reference")
def save_reference(req: ReferenceSave):
    """Save a graph made in the editor as the reference (ground truth) for a rule."""
    p = experiment.reference_path(req.key)
    if p.exists() and not req.overwrite:
        raise HTTPException(409, f"{p.name} exists.")
    g = RuleGraph.from_dict({**req.graph, "clause_id": req.key})
    g.interpretation = req.graph.get("interpretation") or "Hand-made reference graph (graph editor)."
    g.meta = {**(g.meta or {}), "reference": True, "made_in": "graph editor"}
    p.parent.mkdir(parents=True, exist_ok=True)
    g.save(p)
    return {"file": str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)}


@app.get("/api/experiments/items")
def experiment_items():
    return [{k: v for k, v in it.items() if k != "figure_paths"} | {"figures": len(it["figure_paths"])} for it in experiment.items(DATA)]


class ExperimentRequest(BaseModel):
    model_id: str
    items: list[str]
    conditions: list[str] = ["text", "text+figure"]
    backends: list[str] = ["openrouter"]
    repeats: int = 1
    api_key: str | None = None
    name: str = ""


def _exp_dir(eid: str) -> Path:
    d = DATA / "experiments" / Path(eid).name
    s = SHOWCASE / "experiments" / Path(eid).name
    return s if not d.exists() and s.exists() else d


def _exp_report(rows: list[dict]) -> dict:
    info = {it["key"]: it for it in experiment.items(DATA)}
    refs = {}
    for k in {r["item"] for r in rows}:
        p = experiment.reference_path(k)
        if p.exists():
            refs[k] = json.loads(p.read_text(encoding="utf-8"))
    return experiment.report(rows, info, refs)


@app.post("/api/experiments")
def start_experiment(req: ExperimentRequest):
    model = _model(req.model_id)
    its = {it["key"]: it for it in experiment.items(DATA)}
    chosen = [its[k] for k in req.items if k in its]
    conds = [c for c in req.conditions if c in experiment.CONDITIONS]
    if not chosen or not conds or not req.backends:
        raise HTTPException(400, "Pick at least one rule, one condition and one model.")
    eid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    d = _exp_dir(eid)
    d.mkdir(parents=True, exist_ok=True)
    plan = [(it, c, be, r) for it in chosen for c in conds for be in req.backends for r in range(max(1, req.repeats))]
    job = EXP_JOBS[eid] = {"id": eid, "name": req.name or eid, "total": len(plan), "done": 0, "rows": [], "finished": False, "current": "", "model": Path(str(getattr(model, "path", req.model_id))).name,
                           "config": {"items": [it["key"] for it in chosen], "conditions": conds, "backends": req.backends, "repeats": req.repeats}}

    def work():
        refs = {it["key"]: experiment.verdicts(model, RuleGraph.load(REFERENCE / it["reference"])) for it in chosen}
        for it, c, be, r in plan:
            job["current"] = f"{it['key']} · {c} · {be} · run {r + 1}"
            try:
                backend = make_backend(be, api_key=req.api_key)
                row = experiment.run_one(model, it, c, backend, refs[it["key"]])
                row["model"] = getattr(backend, "model", None)
            except Exception as e:
                row = {"item": it["key"], "condition": c, "ok": False, "all_correct": False, "error": str(e)}
            row.update(backend=be, repeat=r)
            job["rows"].append(row)
            job["done"] += 1
            (d / "results.json").write_text(json.dumps({k: v for k, v in job.items() if k != "rows"} | {"rows": job["rows"]}, ensure_ascii=False, default=str), encoding="utf-8")
        job["finished"] = True
        job["current"] = ""
        (d / "results.json").write_text(json.dumps({k: v for k, v in job.items() if k != "rows"} | {"rows": job["rows"]}, ensure_ascii=False, default=str), encoding="utf-8")

    threading.Thread(target=work, daemon=True).start()
    return {"id": eid, "total": len(plan)}


def _exp_job(eid: str) -> dict:
    if eid in EXP_JOBS:
        return EXP_JOBS[eid]
    f = _exp_dir(eid) / "results.json"
    if not f.exists():
        raise HTTPException(404, "No such experiment.")
    return json.loads(f.read_text(encoding="utf-8"))


@app.get("/api/experiments")
def list_experiments():
    out = []
    stored = sorted((SHOWCASE / "experiments").glob("*/results.json"))
    for f in stored + sorted((DATA / "experiments").glob("*/results.json"), reverse=True):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        out.append({k: j.get(k) for k in ("id", "name", "total", "done", "finished", "config", "showcase")})
    return out


@app.get("/api/showcase")
def showcase():
    """Curated cases from the pilots: clause, figure, sample and stored rule graphs (replayed without an LLM)."""
    f = SHOWCASE / "cases.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


@app.get("/api/experiments/{eid}")
def experiment_status(eid: str):
    j = _exp_job(eid)
    rows = j.get("rows", [])
    slim = [{k: v for k, v in r.items() if k not in ("graph", "trace")} for r in rows]
    return _jsonable({k: v for k, v in j.items() if k != "rows"} | {"rows": slim, "report": _exp_report(rows) if rows else None})


@app.get("/api/experiments/{eid}/csv")
def experiment_csv(eid: str):
    import csv
    import io

    rows = _exp_job(eid).get("rows", [])
    keys = ["item", "condition", "backend", "model", "repeat", "ok", "all_correct", "element_agreement", "nodes", "explored", "errors", "figure_share", "input_tokens", "output_tokens", "seconds", "error"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=keys, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    from fastapi.responses import Response

    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="experiment-{Path(eid).name}.csv"'})


class ReplayRequest(BaseModel):
    model_id: str
    rule: dict | None = None
    reference: str | None = None  # clause id of a reference graph in rules/reference


def _reference_file(name: str) -> Path:
    """Reference graph by file stem ('ADA-604.2'), experiment key ('ADA-Standards__404.2.3#r1') or
    clause#rule as the Documents tab writes it ('404.2.3#r1')."""
    stem = Path(name.replace("#", "__")).name
    p = REFERENCE / f"{stem}.rule.json"
    if p.exists():
        return p
    hits = sorted(REFERENCE.glob(f"*__{stem}.rule.json"))
    if len(hits) == 1:
        return hits[0]
    raise HTTPException(404, f"No reference graph for {name}." + (f" Several match: {', '.join(h.name for h in hits)}" if hits else ""))


@app.post("/api/replay")
def replay(req: ReplayRequest):
    """Execute a rule graph without any language model (reference graphs or saved agent rules)."""
    model = _model(req.model_id)
    if req.reference:
        g = RuleGraph.load(_reference_file(req.reference))
    elif req.rule:
        try:
            g = RuleGraph.from_dict(req.rule)
        except (ToolError, KeyError, TypeError) as e:
            raise HTTPException(400, f"Bad rule graph: {e}") from e
    else:
        raise HTTPException(400, "Give rule or reference.")
    trace = Trace()
    evs = []
    for n in g.nodes:
        out = execute_node(model, n, trace)
        evs.append({"type": "node", "node": asdict(n), "summary": out, "result": trace.results.get(n.id), "error": trace.errors.get(n.id)})
    evs.append({"type": "done", "graph": g.to_json(), "rule_stats": g.provenance_stats(), "kept": [n.id for n in g.prune().nodes] if g.outputs else [n.id for n in g.nodes], "limitations": "", "usage": {}})
    return _jsonable({"events": evs})


# ----------------------------------------------------------------------------- visual comparison (separate mode)
# Regulation figure next to drawings of BIM elements; the model judges by looking. Not part of the
# tool-composition experiments. Runs are logged under webdata/visual/<id>/.


def _visual_dir() -> Path:
    return DATA / "visual"


@app.get("/api/models/{mid}/snapshot")
def model_snapshot(mid: str, ids: str, view: str = "plan", along: str = "x", cut: float | None = None, w: float | None = None, h: float | None = None,
                   cu: float | None = None, cv: float | None = None, labels: str = "targets"):
    """PNG drawing of elements (comma-separated STEP ids): plan, section or elevation."""
    m = _model(mid)
    try:
        targets = [int(x) for x in ids.split(",") if x.strip()]
        snap = render_snapshot(m, targets, view=view, along=along, cut_mm=cut, window_mm=[w, h] if w and h else None,
                               center_mm=[cu, cv] if cu is not None and cv is not None else None, labels=labels)
    except (ValueError, KeyError, RuntimeError) as e:
        raise HTTPException(400, str(e)) from e
    return Response(snap.png, media_type="image/png", headers={"X-Snapshot": json.dumps(_jsonable(snap.meta))[:7000]})


class VisualRequest(BaseModel):
    model_id: str
    clause_id: str = ""
    title: str = ""
    text: str = ""
    task: str = ""
    task_title: str = ""
    figures: list[dict] = []
    inputs: str = "text+figure"  # or "figure" / "text"
    targets: list[int]
    first_views: list[str] = ["plan"]
    backend: str = "anthropic"
    api_key: str | None = None
    max_drawings: int = 16


def _visual_job(job: dict, req: VisualRequest):
    try:
        model = _model(req.model_id)
        clause = {"id": req.clause_id, "title": req.title or req.clause_id, "text": req.text, "task": req.task, "task_title": req.task_title,
                  "figures": [{"caption": f.get("caption", "")} for f in req.figures], "figure_paths": [_figure_path(f) for f in req.figures]}
        provider = req.backend.split(":")[0]
        env = {"anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY"}.get(provider)
        if env and not (req.api_key or os.environ.get(env)):
            raise RuntimeError(f"No {provider} API key. Add {env} to .env and restart, or paste a key in the API key field.")
        backend = make_backend(req.backend, api_key=req.api_key or None)
        run = run_visual(model, clause, req.targets, backend, _visual_dir(), inputs=req.inputs, first_views=tuple(v for v in req.first_views if v),
                         max_drawings=req.max_drawings, run_id=job["id"], on_event=lambda e: _event(job, _jsonable(e)))
        tokens = {k: sum((u.get(k) or 0) for u in run.usage) for k in ("input_tokens", "output_tokens")}
        _event(job, {"type": "done", "result": _jsonable(run.result), "usage": tokens, "run": run.id})
    except Exception as e:
        _event(job, {"type": "error", "message": str(e), "trace": traceback.format_exc()[-1500:]})
    finally:
        job["finished"] = True


@app.post("/api/visual")
def start_visual(req: VisualRequest):
    jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    job = {"id": jid, "events": [], "finished": False, "t0": time.time()}
    JOBS[jid] = job  # events stream through /api/runs/{jid}/events
    threading.Thread(target=_visual_job, args=(job, req), daemon=True).start()
    return {"id": jid}


def _visual_run_dir(rid: str) -> Path:
    d = _visual_dir() / Path(rid).name
    s = SHOWCASE / "visual" / Path(rid).name
    return s if not d.exists() and s.exists() else d


@app.get("/api/visual")
def visual_runs():
    stored = [r | {"showcase": True} for r in sorted(list_visual_runs(SHOWCASE / "visual"), key=lambda r: r["id"])]
    return stored + list_visual_runs(_visual_dir())


@app.get("/api/visual/{rid}")
def visual_run(rid: str):
    p = _visual_run_dir(rid) / "run.json"
    if not p.exists():
        raise HTTPException(404, "No such visual run.")
    return json.loads(p.read_text(encoding="utf-8"))


@app.get("/api/visual/{rid}/drawings/{name}")
def visual_drawing(rid: str, name: str):
    p = _visual_run_dir(rid) / "drawings" / Path(name).name
    if not p.exists():
        raise HTTPException(404, "No such drawing.")
    return FileResponse(p, media_type="image/png")
