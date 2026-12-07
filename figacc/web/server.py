"""Local web app for the demo.

    python -m figacc.web            # then open http://127.0.0.1:8000

Runs on your own machine only (binds to 127.0.0.1). API keys come from .env, or from the
key field in the page, which is kept in memory for that one run and never written to disk.
"""

from __future__ import annotations

import inspect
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
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel

from ..agent import run_agent
from ..docs import extract_figures, figures_for_clause, find_clause
from ..graph import RuleGraph, Trace, execute_node
from ..llm import make_backend
from ..inspect_ifc import element_properties, spatial_tree
from ..model import Model
from ..report import _importmap, _jsonable
from ..tools import REGISTRY

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "webdata"
PRESETS = ROOT / "regulations"
SAMPLES = ROOT / "samples"
REFERENCE = ROOT / "rules" / "reference"

app = FastAPI(title="FigureACC demo")
MODELS: dict[str, Model] = {}
DOCS: dict[str, dict] = {}
JOBS: dict[str, dict] = {}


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
    return page.replace("__IMPORTMAP__", _importmap())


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
        out.append({"name": t.name, "stage": t.stage, "output": t.output, "description": t.description, "parameters": t.parameters, "node_inputs": t.node_inputs, "source": src})
    return out


# ----------------------------------------------------------------------------- models


@app.post("/api/models")
async def upload_model(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".ifc"):
        raise HTTPException(400, "Upload an .ifc file.")
    mid = uuid.uuid4().hex[:10]
    (DATA / "models").mkdir(parents=True, exist_ok=True)
    with open(DATA / "models" / f"{mid}.ifc", "wb") as fh:
        shutil.copyfileobj(file.file, fh)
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
    shutil.copy(src, DATA / "models" / f"{mid}.ifc")
    MODELS.pop(mid, None)
    return _model_info(mid, src.name)


@app.get("/api/models/{mid}/meshes")
def meshes(mid: str):
    return _model(mid).mesh_payload()


_OR_CACHE: dict = {}
# newest model of each family is suggested first: (label, id prefix, required word, excluded words)
_OR_PICKS = [
    ("Claude Sonnet", "anthropic/claude", "sonnet", ()),
    ("Claude Opus", "anthropic/claude", "opus", ()),
    ("Gemini Pro", "google/gemini", "pro", ("image", "preview-tts")),
    ("GPT", "openai/gpt-", "", ("mini", "nano", "oss", "audio", "image", "chat", "codex", "search")),
    ("Gemini Flash", "google/gemini", "flash", ("lite", "image")),
    ("Qwen VL (open weights)", "qwen/", "vl", ()),
]


def openrouter_vision_tool_models(data: list[dict]) -> list[dict]:
    """Models that accept images and tool calls, newest of the main families first."""
    rows = []
    for m in data:
        arch = m.get("architecture") or {}
        if "image" not in (arch.get("input_modalities") or []) or "tools" not in (m.get("supported_parameters") or []):
            continue
        pr = m.get("pricing") or {}
        price = lambda k: round(float(pr.get(k) or 0) * 1e6, 2)  # noqa: E731
        rows.append({"id": m["id"], "name": m.get("name", m["id"]), "created": m.get("created", 0), "context": m.get("context_length"), "in_per_m": price("prompt"), "out_per_m": price("completion")})
    rows.sort(key=lambda r: -r["created"])
    picks = []
    for label, prefix, word, bad in _OR_PICKS:
        for r in rows:
            i = r["id"].lower()
            if i.startswith(prefix) and word in i and not any(b in i for b in bad) and ":free" not in i and r not in picks:
                picks.append({**r, "recommended": label})
                break
    return picks + [r for r in rows if r["id"] not in {p["id"] for p in picks}]


@app.get("/api/openrouter/models")
def openrouter_models():
    if time.time() - _OR_CACHE.get("t", 0) > 3600:
        import httpx

        try:
            r = httpx.get("https://openrouter.ai/api/v1/models", timeout=20)
            r.raise_for_status()
            _OR_CACHE.update(t=time.time(), models=openrouter_vision_tool_models(r.json()["data"]))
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


@app.post("/api/docs")
async def upload_doc(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Upload a PDF.")
    did = uuid.uuid4().hex[:10]
    d = DATA / "docs" / did
    d.mkdir(parents=True, exist_ok=True)
    pdf = d / "source.pdf"
    with open(pdf, "wb") as fh:
        shutil.copyfileobj(file.file, fh)
    t0 = time.time()
    res = extract_figures(pdf, d / "figures")
    res["name"] = file.filename
    DOCS[did] = res
    (d / "index.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    return {"id": did, "name": file.filename, "pages": len(res["pages"]), "sections": len(res["sections"]), "figures": res["figures"], "seconds": round(time.time() - t0, 1)}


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
        _event(job, {"type": "done", "graph": run.graph.to_json(), "rule_stats": rule.provenance_stats(), "kept": [n.id for n in rule.nodes], "limitations": run.limitations, "usage": tokens})
    except Exception as e:  # report every failure to the page
        _event(job, {"type": "error", "message": str(e), "trace": traceback.format_exc()[-1500:]})
    finally:
        job["finished"] = True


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


class ReplayRequest(BaseModel):
    model_id: str
    rule: dict | None = None
    reference: str | None = None  # clause id of a reference graph in rules/reference


@app.post("/api/replay")
def replay(req: ReplayRequest):
    """Execute a rule graph without any language model (reference graphs or saved agent rules)."""
    model = _model(req.model_id)
    if req.reference:
        g = RuleGraph.load(REFERENCE / f"{Path(req.reference).name}.rule.json")
    elif req.rule:
        tmp = DATA / "tmp_rule.json"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(req.rule), encoding="utf-8")
        g = RuleGraph.load(tmp)
    else:
        raise HTTPException(400, "Give rule or reference.")
    trace = Trace()
    evs = []
    for n in g.nodes:
        out = execute_node(model, n, trace)
        evs.append({"type": "node", "node": asdict(n), "summary": out, "result": trace.results.get(n.id), "error": trace.errors.get(n.id)})
    evs.append({"type": "done", "graph": g.to_json(), "rule_stats": g.provenance_stats(), "kept": [n.id for n in g.nodes], "limitations": "", "usage": {}})
    return _jsonable({"events": evs})
