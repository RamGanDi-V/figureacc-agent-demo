"""Visual comparison mode: BIM drawings and the figure-vs-drawing loop (scripted model, no network)."""

import json
import time

import pytest
from fastapi.testclient import TestClient

import figacc.web.server as server
from figacc.llm import Backend, OpenRouterBackend, ToolCall, Turn
from figacc.snapshot import describe, render
from figacc.visual import list_runs, run_visual
from tests.test_openrouter import FakeCompletions, _resp
from tests.test_pipeline import model  # noqa: F401  (fixture)

PNG = b"\x89PNG\r\n\x1a\n"


def _id(m, name):
    return next(e.id() for e in m.ifc.by_type("IfcProduct") if e.Name == name)


def test_plan_section_elevation(model):
    doors = [_id(model, n) for n in ("D-A", "D-B", "D-C")]
    plan = render(model, doors, "plan")
    assert plan.png.startswith(PNG) and [t["tag"] for t in plan.meta["targets"]] == ["T1", "T2", "T3"]
    assert plan.meta["cut_mm"] == 1000 and plan.meta["elements_cut"] >= 3  # doors and walls cut at 1 m
    cp4 = _id(model, "CP-4")
    sec = render(model, [cp4], "section", along="x", window_mm=[300, 60], tags={cp4: "T7"})
    assert sec.meta["targets"][0]["tag"] == "T7" and sec.meta["window_mm"] == [300, 60] and not sec.meta["notes"]
    assert "SECTION" in describe(sec.meta) and "T7 = CP-4" in describe(sec.meta)
    ele = render(model, [doors[2]], "elevation", along="x")
    assert ele.meta["cut_mm"] is None and ele.png.startswith(PNG)
    with pytest.raises(ValueError):
        render(model, doors, "isometric")


class Looker(Backend):
    """Asks for one section, submits once without T2 (rejected), then with every target."""

    name = "anthropic"
    model = "fake/looker"

    def __init__(self):
        self.images, self.results = None, []
        self.script = [
            [ToolCall("a", "render_view", {"targets": ["T1"], "view": "section", "along": "x", "window_mm": [300, 60]})],
            [ToolCall("b", "submit_verdicts", {"verdicts": [{"target": "T1", "verdict": "fail", "observed": "pile 14 mm", "reason": "> 13"}],
                                               "interpretation": "i", "figure_findings": "f", "limitations": ""})],
            [ToolCall("c", "submit_verdicts", {"verdicts": [{"target": "T1", "verdict": "fail", "observed": "pile 14 mm", "reason": "> 13"},
                                                            {"target": "T2", "verdict": "pass", "observed": "pile 8 mm", "reason": "<= 13"}],
                                               "interpretation": "i", "figure_findings": "f", "limitations": ""})],
        ]

    def start(self, system, text, images, tools):
        self.images, self.text, self.tools = images, text, [t["name"] for t in tools]

    def step(self):
        return Turn("looking", self.script.pop(0), False, {"input_tokens": 10, "output_tokens": 2})

    def add_results(self, results):
        self.results.append(results)


def test_visual_loop_logs_everything(model, tmp_path):
    fig = tmp_path / "fig.png"
    fig.write_bytes(PNG + b"fake")
    clause = {"id": "302.2", "title": "Carpet", "text": "Pile height 13 mm max.", "figures": [{"caption": "Figure 302.2"}], "figure_paths": [fig]}
    be = Looker()
    run = run_visual(model, clause, [_id(model, "CP-4"), _id(model, "CP-1")], be, tmp_path / "visual", run_id="r1")
    assert be.tools == ["render_view", "submit_verdicts"]  # no measuring or checking tools
    assert be.images[0] == fig and be.images[1].startswith(PNG) and len(be.images) == 2  # figure, then the plan overview
    assert "T1: CP-4" in be.text and "T2: CP-1" in be.text
    shot = be.results[0][0]
    assert shot[3] and shot[3][0].startswith(PNG) and "SECTION" in shot[1]  # the drawing goes back as an image
    assert be.results[1][0][2] and "T2" in be.results[1][0][1]  # a missing verdict is refused
    assert [v["name"] for v in run.result["verdicts"]] == ["CP-4", "CP-1"]
    d = json.loads((tmp_path / "visual" / "r1" / "run.json").read_text())
    assert len(d["drawings"]) == 2 and (tmp_path / "visual" / "r1" / "drawings" / d["drawings"][1]["file"]).exists()
    assert (tmp_path / "visual" / "r1" / "prompt.txt").exists() and (tmp_path / "visual" / "r1" / "transcript.json").exists()
    assert list_runs(tmp_path / "visual")[0]["counts"] == {"pass": 1, "fail": 1, "not_applicable": 0, "cannot_tell": 0}


def test_openrouter_tool_images_follow_as_user_message():
    be = OpenRouterBackend("some/model", api_key="dummy")
    be.client.chat.completions = FakeCompletions([_resp(text="ok")])
    be.start("s", "t", [], [])
    be.add_results([("t0", "Drawing D1", False, [PNG + b"x"]), ("t1", "no image", False)])
    tool_msgs = [m for m in be.messages if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in tool_msgs] == ["t0", "t1"]
    last = be.messages[-1]
    assert last["role"] == "user" and last["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_web_snapshot_and_visual_run(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "make_backend", lambda spec, api_key=None: Looker())
    c = TestClient(server.app)
    mid = c.post("/api/models/sample/ada_pilot.ifc").json()["id"]
    els = {e["name"]: e["id"] for e in c.get(f"/api/models/{mid}/elements").json()}
    r = c.get(f"/api/models/{mid}/snapshot", params={"ids": els["CP-4"], "view": "section", "w": 300, "h": 60})
    assert r.status_code == 200 and r.content.startswith(PNG) and json.loads(r.headers["X-Snapshot"])["view"] == "section"
    assert c.get(f"/api/models/{mid}/snapshot", params={"ids": els["CP-4"], "view": "nope"}).status_code == 400
    jid = c.post("/api/visual", json={"model_id": mid, "clause_id": "302.2", "text": "x", "targets": [els["CP-4"], els["CP-1"]], "api_key": "dummy"}).json()["id"]
    for _ in range(100):
        if server.JOBS[jid]["finished"]:
            break
        time.sleep(0.1)
    evs = [json.loads(l[6:]) for l in c.get(f"/api/runs/{jid}/events").text.splitlines() if l.startswith("data: {")]
    types = [e["type"] for e in evs if e]
    assert types.count("drawing") == 2 and "verdicts" in types and types[-1] == "done", types
    run = c.get(f"/api/visual/{jid}").json()
    assert run["result"]["verdicts"][0]["verdict"] == "fail"
    assert c.get(f"/api/visual/{jid}/drawings/{run['drawings'][0]['file']}").status_code == 200
    assert c.get("/api/visual").json()[0]["id"] == jid
