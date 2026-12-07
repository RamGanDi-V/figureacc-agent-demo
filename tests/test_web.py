"""Web app API, with the agent driven by a scripted backend (no API key needed)."""

import json
import time

import pytest
from fastapi.testclient import TestClient

import figacc.web.server as server
from tests.test_pipeline import ScriptedBackend


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DATA", tmp_path)
    return TestClient(server.app)


def test_tools_and_config(client):
    assert {t["name"] for t in client.get("/api/tools").json()} >= {"select_by_class", "check_values"}
    cfg = client.get("/api/config").json()
    assert "ada_pilot.ifc" in cfg["samples"] and any(p["id"] == "ADA-604.2" for p in cfg["presets"])


def test_reference_replay(client):
    mid = client.post("/api/models/sample/ada_pilot.ifc").json()["id"]
    assert len(client.get(f"/api/models/{mid}/meshes").json()) > 10
    evs = client.post("/api/replay", json={"model_id": mid, "reference": "ADA-404.2.3"}).json()["events"]
    checks = evs[-2]["result"]["results"]
    assert sorted(v["pass"] for v in checks.values()) == [False, False, True]


def test_agent_run_streams_nodes(client, monkeypatch):
    script = [
        ("select_by_class", {"ifc_class": "IfcDoor"}),
        ("measure_width", {"input": "n1", "datum": "door_face_to_stop"}),
        ("check_values", {"input": "n2", "operator": ">=", "threshold": 815, "requirement": "815 mm"}),
        ("submit_rule", {"outputs": ["n3"], "interpretation": "i", "figure_findings": "f", "limitations": ""}),
    ]
    monkeypatch.setattr(server, "make_backend", lambda spec, api_key=None: ScriptedBackend(list(script)))
    mid = client.post("/api/models/sample/ada_pilot.ifc").json()["id"]
    jid = client.post("/api/runs", json={"model_id": mid, "clause_id": "ADA-404.2.3", "text": "x", "backend": "anthropic", "api_key": "dummy"}).json()["id"]
    for _ in range(50):
        if server.JOBS[jid]["finished"]:
            break
        time.sleep(0.1)
    body = client.get(f"/api/runs/{jid}/events").text
    evs = [json.loads(l[6:]) for l in body.splitlines() if l.startswith("data: {")]
    types = [e["type"] for e in evs if e]
    assert types.count("node") == 3 and types[-1] == "done", types
    assert client.get(f"/api/runs/{jid}/rule").status_code == 200


def test_missing_key_message(client, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    mid = client.post("/api/models/sample/ada_pilot.ifc").json()["id"]
    jid = client.post("/api/runs", json={"model_id": mid, "clause_id": "c", "text": "x"}).json()["id"]
    for _ in range(30):
        if server.JOBS[jid]["finished"]:
            break
        time.sleep(0.1)
    assert "No anthropic API key" in server.JOBS[jid]["events"][-1]["message"]


def test_model_tree_and_element_properties(client):
    mid = client.post("/api/models/sample/ada_pilot.ifc").json()["id"]
    tree = client.get(f"/api/models/{mid}/tree").json()
    assert tree["class"] == "IfcProject"
    storey = tree["children"][0]["children"][0]["children"][0]
    assert storey["class"] == "IfcBuildingStorey"
    door = next(g for g in storey["children"] if g.get("group") == "IfcDoor")["children"][0]
    p = client.get(f"/api/models/{mid}/elements/{door['id']}").json()
    assert p["type"]["class"] == "IfcDoorType" and p["geometry"]["size_mm"][2] > 2000
    assert any("LiningThickness" in v for v in p["type"]["psets"].values())
    assert "Contained in" in p["relations"]
    assert client.get(f"/api/models/{mid}/elements/999999").status_code == 404


def test_tool_stats_after_run(client, monkeypatch):
    script = [
        ("select_by_class", {"ifc_class": "IfcDoor"}),
        ("measure_width", {"input": "n1", "datum": "door_face_to_stop", "provenance": [{"arg": "datum", "source": "figure", "evidence": "fig"}]}),
        ("measure_height", {"input": "n1", "measure": "extent"}),
        ("check_values", {"input": "n2", "operator": ">=", "threshold": 815, "requirement": "815 mm"}),
        ("submit_rule", {"outputs": ["n4"], "interpretation": "i", "figure_findings": "f", "limitations": ""}),
    ]
    monkeypatch.setattr(server, "make_backend", lambda spec, api_key=None: ScriptedBackend(list(script)))
    mid = client.post("/api/models/sample/ada_pilot.ifc").json()["id"]
    jid = client.post("/api/runs", json={"model_id": mid, "clause_id": "c", "text": "x", "backend": "openrouter:a/b", "api_key": "k", "inputs": "text"}).json()["id"]
    for _ in range(50):
        if server.JOBS[jid]["finished"]:
            break
        time.sleep(0.1)
    st = client.get("/api/tools/stats").json()
    assert st["records"] == 1 and st["available_models"] == ["openrouter:a/b"]
    by = {t["tool"]: t for t in st["tools"]}
    assert by["measure_width"]["kept"] == 1 and by["measure_width"]["provenance"] == {"figure": 1}
    assert by["measure_width"]["args"]["datum"] == {"door_face_to_stop": 1}
    assert by["measure_height"]["calls"] == 1 and by["measure_height"]["kept"] == 0  # explored, not in the rule
    assert st["top_chains"][0]["chain"] == "select_by_class → measure_width → check_values"
    assert st["recent"][0]["inputs"] == "text"
    ref = client.get("/api/tools/stats?source=reference").json()
    assert ref["records"] == len(list(server.REFERENCE.glob("*.rule.json"))) and ref["tools"][0]["calls"] > 0


def test_pdf_upload_reports_progress(client, tmp_path):
    import pymupdf

    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page().insert_text((50, 60), "101.1 Scope. Text.", fontsize=9)
    doc.save(tmp_path / "x.pdf")
    did = client.post("/api/docs", files={"file": ("x.pdf", (tmp_path / "x.pdf").read_bytes(), "application/pdf")}, data={"engine": "pymupdf"}).json()["id"]
    for _ in range(50):
        p = client.get(f"/api/docs/{did}/progress").json()
        if p["finished"]:
            break
        time.sleep(0.1)
    assert p["error"] is None and p["fraction"] == 1.0 and p["result"]["pages"] == 3


def test_edited_graph_replay(client):
    """A graph rewired by hand in the editor: nodes out of order, a changed threshold, an extra branch."""
    mid = client.post("/api/models/sample/ada_pilot.ifc").json()["id"]
    rule = {
        "clause_id": "ADA-404.2.3",
        "nodes": [
            {"id": "n3", "tool": "check_values", "args": {"input": "n2", "operator": ">=", "threshold": 900, "requirement": "900 mm"}, "provenance": [{"arg": "threshold", "source": "manual", "evidence": "set by hand"}]},
            {"id": "n1", "tool": "select_by_class", "args": {"ifc_class": "IfcDoor"}},
            {"id": "n2", "tool": "measure_width", "args": {"input": "n1", "datum": "door_face_to_stop"}},
            {"id": "n4", "tool": "aggregate", "args": {"input": "n2", "op": "min"}},
        ],
        "outputs": [],
    }
    evs = client.post("/api/replay", json={"model_id": mid, "rule": rule}).json()["events"]
    assert [e["node"]["id"] for e in evs if e["type"] == "node"] == ["n1", "n2", "n3", "n4"]
    done = evs[-1]
    assert done["graph"]["outputs"] == ["n3"] and done["kept"] == ["n1", "n2", "n3"]
    assert all(v["pass"] is False for v in evs[2]["result"]["results"].values())
    rule["nodes"][1]["args"]["ifc_class"] = "IfcDoor"
    rule["nodes"][2]["args"]["input"] = "n3"
    rule["nodes"][0]["args"]["input"] = "n2"
    assert client.post("/api/replay", json={"model_id": mid, "rule": rule}).status_code == 400  # n2 <-> n3 loop


def test_tool_ports(client):
    t = {x["name"]: x for x in client.get("/api/tools").json()}
    assert t["check_values"]["accepts"] == {"input": ["values"]} and t["construct_clear_space"]["out_kind"] == "regions"


def test_bundled_source_documents(client):
    import time

    names = [s["name"] for s in client.get("/api/sources").json()]
    if "bca-coa2025.pdf" not in names:
        pytest.skip("source PDF not in the repository")
    j = client.post("/api/docs/source/bca-coa2025.pdf").json()
    for _ in range(600):
        p = client.get(f"/api/docs/{j['id']}/progress").json()
        if p["finished"]:
            break
        time.sleep(0.2)
    assert p["error"] is None and len(p["result"]["figures"]) > 80
    secs = client.get(f"/api/docs/{j['id']}/sections").json()
    assert any(s["figures"] for s in secs)
    fig = p["result"]["figures"][0]
    r = client.get(f"/api/docs/{j['id']}/page/{fig['page']}?hl={fig['id']}")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"


def test_atomic_rules_draft_and_save(client, monkeypatch, tmp_path):
    from figacc import atomic

    monkeypatch.setattr(atomic, "ATOMIC_DIR", tmp_path)
    rules = [{"id": "r1", "title": "clear width", "obligation_quote": "Door openings shall provide a clear width of 32 inches (815 mm) minimum",
              "comparison": {"operator": ">=", "threshold": 815, "unit": "mm"}, "measurement": {"quote": "not in the text", "convention": "x"},
              "exceptions": [], "checkable": True, "figures": [{"figure": "f1", "slot": "measurement", "role": "F4", "note": "datum"}]},
             {"id": "r2", "title": "bogus", "obligation_quote": "not in the text either", "comparison": {"operator": ">=", "threshold": 1},
              "exceptions": [{"id": "e1", "quote": "clear\nwidth", "checkable": False}], "checkable": True, "figures": [{"figure": "zz", "slot": "other", "role": "F1", "note": ""}]}]

    class Fake(ScriptedBackend):
        model = "fake"

    monkeypatch.setattr(server, "make_backend", lambda spec, api_key=None: Fake([("submit_atomic_rules", {"rules": rules})]))
    text = "Door openings shall provide a clear\nwidth of 32 inches (815 mm) minimum."
    d = client.post("/api/atomic/draft", json={"doc": "ADA.pdf", "clause_id": "404.2.3", "text": text, "figures": []}).json()
    assert [r["quotes_missing"] for r in d["rules"]] == [["measurement"], ["obligation"]] and d["status"] == "draft"
    r = client.post("/api/atomic/save", json={"doc": "ADA.pdf", "clause_id": "404.2.3", "data": {**d, "status": "confirmed", "clause_text": text, "figures_available": ["f1"]}}).json()
    assert r["status"] == "confirmed" and r["rules"][0]["figures"][0]["known"] and not r["rules"][1]["figures"][0]["known"]
    assert client.get("/api/atomic/rule", params={"doc": "ADA.pdf", "clause": "404.2.3"}).json()["clause_id"] == "404.2.3"
    assert client.get("/api/atomic").json()[0]["status"] == "confirmed"


def test_experiment_reports_figure_gain(client, monkeypatch):
    """A model that reads the datum from the figure: text only fails once the measuring sentence is gone."""
    import time

    from tests.fake_backends import FigAware

    monkeypatch.setattr(server, "make_backend", lambda spec, api_key=None: FigAware())
    keys = [i["key"] for i in client.get("/api/experiments/items").json()]
    assert "ADA-404.2.3~no-convention" in keys
    mid = client.post("/api/models/sample/ada_pilot.ifc").json()["id"]
    j = client.post("/api/experiments", json={"model_id": mid, "items": ["ADA-404.2.3", "ADA-404.2.3~no-convention"], "conditions": ["text", "text+figure"], "backends": ["openrouter:fake"]}).json()
    for _ in range(200):
        s = client.get(f"/api/experiments/{j['id']}").json()
        if s["finished"]:
            break
        time.sleep(0.1)
    rep = s["report"]
    acc = {r["condition"]: r["accuracy"] for r in rep["summary"]}
    assert acc == {"text": 0.5, "text+figure": 1.0}
    ch = rep["changes"][0]
    assert ch["item"] == "ADA-404.2.3~no-convention" and ch["gain"] == 1.0
    d = ch["diff"][0]
    assert (d["tool"], d["arg"], d["text"], d["text_figure"], d["text_figure_source"], d["fixed"]) == ("measure_width", "datum", "overall", "door_face_to_stop", "figure", True)
    assert client.get(f"/api/experiments/{j['id']}/csv").text.startswith("item,condition")


def test_port_kinds_match_tool_inputs(client):
    """Every node input port declares the result kinds its tool really reads."""
    t = {x["name"]: x for x in client.get("/api/tools").json()}
    assert t["filter_by_value"]["accepts"] == {"input": ["values"]}
    assert t["measure_projection"]["accepts"] == {"regions": ["regions"], "obstacles": ["elements"]}


def test_viewer_assets_and_fragments_cache(client):
    """The browser viewer (That Open Fragments) gets vendored modules, the raw IFC and a frag cache."""
    page = client.get("/").text
    assert '"fragments": "/vendor/fragments.bundle.mjs"' in page
    for path, kind in [("/vendor/fragments.bundle.mjs", "javascript"), ("/vendor/worker.min.mjs", "javascript"),
                       ("/vendor/web-ifc.wasm", "wasm"), ("/vendor/three/three.module.min.js", "javascript")]:
        r = client.get(path)
        assert r.status_code == 200 and kind in r.headers["content-type"], path
    mid = client.post("/api/models/sample/ada_pilot.ifc").json()["id"]
    els = client.get(f"/api/models/{mid}/elements").json()
    assert {e["name"] for e in els if e["class"] == "IfcDoor"} == {"D-A", "D-B", "D-C"} and "verts" not in els[0]
    assert client.get(f"/api/models/{mid}/ifc").content.startswith(b"ISO-10303-21")
    client.put(f"/api/models/{mid}/frag", content=b"")  # empty body is refused
    assert client.put(f"/api/models/{mid}/frag", content=b"\x01\x02frag").json()["bytes"] == 6
    assert client.get(f"/api/models/{mid}/frag").content == b"\x01\x02frag"
    # loading the same sample again keeps the IFC untouched, so the cache stays valid
    client.post("/api/models/sample/ada_pilot.ifc")
    assert client.get(f"/api/models/{mid}/frag").status_code == 200


def test_adcc_tagging(client):
    """Sentence step + one ADCC code per rule; checkable follows the code; per-document counts."""
    from figacc import atomic

    meta = client.get("/api/atomic/meta").json()
    assert "CG-D-D" in meta["rule_codes"] and "N-S-P" in meta["rule_codes"] and "N-A" in meta["sentence_tags"]
    assert "N-C-S" not in meta["rule_codes"]  # headings never become rules
    d = atomic.check({"rules": [{"id": "r1", "obligation_quote": "a", "adcc": "CG-D-D"}, {"id": "r2", "obligation_quote": "b", "adcc": {"code": "N-S-P", "reason": "test"}},
                                 {"id": "r3", "obligation_quote": "c", "exceptions": [{"id": "e1", "quote": "a", "adcc": "N-S-D"}]}]}, "a b c", [])
    assert [r["checkable"] for r in d["rules"][:2]] == [True, False] and d["rules"][2]["exceptions"][0]["checkable"] is False
    assert d["summary"]["checkable"] == 1 and d["summary"]["not_checkable"] == 1 and d["summary"]["untagged"] == 1
    assert client.post("/api/atomic/split", json={"text": "302.2 Carpet. Pile height shall be max. EXCEPTIONS: 1. In alterations, x."}).json() == \
        ["302.2 Carpet.", "Pile height shall be max.", "EXCEPTIONS: 1. In alterations, x."]
    s = client.get("/api/atomic/summary", params={"doc": "ADA-Standards.pdf"}).json()
    ids = {c["clause_id"] for c in s["clause_list"]}
    assert {"302.2", "302.3", "404.2.3"} <= ids and s["checkable"] + s["not_checkable"] + s["untagged"] == s["rules"]
    for c in ("302.2", "302.3", "404.2.3"):  # seeded drafts: every quote verbatim, every rule coded
        x = atomic.load("ADA-Standards.pdf", c)
        assert all(not r["quotes_missing"] and r["adcc"]["known"] for r in x["rules"]) and all(t["found"] for t in x["sentences"])
