"""OpenRouter backend message format, with a fake OpenAI client (no network)."""

from openai.types.chat import ChatCompletion

from figacc.agent import load_clause, run_agent
from figacc.llm import OpenRouterBackend
from tests.test_pipeline import CLAUSES, model  # noqa: F401  (fixture)


def _resp(calls=None, text=None):
    msg = {"role": "assistant", "content": text}
    if calls:
        msg["tool_calls"] = [{"id": f"t{i}", "type": "function", "function": {"name": n, "arguments": a}} for i, (n, a) in enumerate(calls)]
    return ChatCompletion.model_validate({
        "id": "x", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "finish_reason": "tool_calls" if calls else "stop", "message": msg}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    })


class FakeCompletions:
    def __init__(self, replies):
        self.replies, self.requests = replies, []

    def create(self, **kw):
        self.requests.append(kw)
        return self.replies.pop(0)


def test_openrouter_images_and_tool_loop(model, tmp_path):
    img = tmp_path / "fig.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    clause = load_clause(CLAUSES, "ADA-404.2.3")
    clause["figure_paths"] = [img]
    be = OpenRouterBackend("some/model", api_key="dummy")
    fake = FakeCompletions([
        _resp([("select_by_class", '{"ifc_class": "IfcDoor"}')], "selecting doors"),
        _resp([("measure_width", '{"input": "n1", "datum": "door_face_to_stop", "provenance": [{"arg": "datum", "source": "figure", "evidence": "fig"}]}')]),
        _resp([("check_values", '{"input": "n2", "operator": ">=", "threshold": 815, "requirement": "815 mm"}')]),
        _resp([("submit_rule", '{"outputs": ["n3"], "interpretation": "i", "figure_findings": "f", "limitations": ""}')]),
    ])
    be.client.chat.completions = fake
    run = run_agent(model, clause, be, inputs="text+figure", log=lambda *_: None)

    first = fake.requests[0]
    user = first["messages"][1]["content"]
    assert any(c["type"] == "image_url" and c["image_url"]["url"].startswith("data:image/png;base64,") for c in user)
    assert {t["function"]["name"] for t in first["tools"]} >= {"select_by_class", "submit_rule"}
    assert first["extra_body"]["provider"]["require_parameters"] is True
    last = fake.requests[-1]["messages"]
    assert [m["role"] for m in last[2:4]] == ["assistant", "tool"] and last[3]["tool_call_id"] == "t0"
    assert run.graph.outputs == ["n3"] and len(run.graph.nodes) == 3


def test_model_list_filter():
    from figacc.llm import openrouter_vision_tool_models

    def m(i, created, img=True, tools=True):
        return {"id": i, "created": created, "architecture": {"input_modalities": ["text"] + (["image"] if img else [])},
                "supported_parameters": ["tools"] if tools else [], "pricing": {"prompt": "0.000003", "completion": "0.000015"}}

    out = openrouter_vision_tool_models([m("anthropic/claude-sonnet-a", 1), m("anthropic/claude-sonnet-b", 2), m("x/text-only", 3, img=False), m("y/no-tools", 4, tools=False), m("openai/gpt-z-mini", 5), m("google/gemini-9-flash", 6), m("google/gemini-9-flash-lite", 7)])
    ids = [r["id"] for r in out]
    assert ids[0] == "google/gemini-9-flash" and out[0]["recommended"].startswith("Best value")
    assert ids[1] == "anthropic/claude-sonnet-b" and out[1]["recommended"] == "Claude Sonnet"
    assert "x/text-only" not in ids and "y/no-tools" not in ids and out[0]["in_per_m"] == 3.0
