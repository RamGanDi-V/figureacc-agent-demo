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
