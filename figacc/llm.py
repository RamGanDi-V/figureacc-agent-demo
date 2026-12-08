"""Model backends with one small interface, so the agent loop does not care who serves the model.

* AnthropicBackend  - Claude through the official Anthropic SDK (default; covered by
                      Claude plan API credits when the key belongs to the linked Console org).
* OpenRouterBackend - any vision model on OpenRouter (GPT, Gemini, Qwen, ...) through its
                      OpenAI-compatible endpoint, for cross-model comparison.

Keys are read from the environment (.env): ANTHROPIC_API_KEY, OPENROUTER_API_KEY.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class Turn:
    text: str
    calls: list[ToolCall]
    done: bool  # model ended its turn without asking for tools
    usage: dict = field(default_factory=dict)


def _b64(path: Path | bytes) -> tuple[str, str]:
    if isinstance(path, (bytes, bytearray)):  # a PNG made in memory (BIM snapshots)
        return "image/png", base64.standard_b64encode(path).decode()
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    return mime, base64.standard_b64encode(path.read_bytes()).decode()


class Backend:
    name = "base"

    def start(self, system: str, text: str, images: list[Path], tools: list[dict]) -> None: ...

    def step(self) -> Turn: ...

    def add_results(self, results: list[tuple]) -> None:
        """results: (tool_call_id, content, is_error[, images]) where images is a list of PNG bytes or paths"""


class AnthropicBackend(Backend):
    name = "anthropic"

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "high", api_key: str | None = None):
        import anthropic

        self.client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        self.model = model
        self.effort = effort

    def start(self, system, text, images, tools):
        content = []
        for p in images:
            mime, data = _b64(p)
            content.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}})
        content.append({"type": "text", "text": text})
        self.system = system
        self.tools = tools
        self.messages = [{"role": "user", "content": content}]

    def step(self) -> Turn:
        resp = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=self.system,
            tools=self.tools,
            messages=self.messages,
            thinking={"type": "adaptive"},
            output_config={"effort": self.effort},
            # on a safety decline, the API retries on a suitable fallback model in the same call
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError(f"Model declined the request: {resp.stop_details}")
        self.messages.append({"role": "assistant", "content": resp.content})
        text = "\n".join(b.text for b in resp.content if b.type == "text")
        calls = [ToolCall(b.id, b.name, dict(b.input)) for b in resp.content if b.type == "tool_use"]
        usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
        if resp.stop_reason == "max_tokens" and not calls:
            raise RuntimeError("Response hit max_tokens before finishing.")
        return Turn(text, calls, done=not calls, usage=usage)

    def add_results(self, results):
        blocks = []
        for i, c, e, *rest in results:
            imgs = rest[0] if rest else []
            if imgs:
                content = [{"type": "text", "text": c}] + [
                    {"type": "image", "source": {"type": "base64", "media_type": m, "data": d}} for m, d in map(_b64, imgs)
                ]
            else:
                content = c
            blocks.append({"type": "tool_result", "tool_use_id": i, "content": content, "is_error": e})
        self.messages.append({"role": "user", "content": blocks})


class OpenRouterBackend(Backend):
    name = "openrouter"

    def __init__(self, model: str, api_key: str | None = None, max_tokens: int = 8192):
        from openai import OpenAI

        self.max_tokens = max_tokens

        key = api_key or os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError("OPENROUTER_API_KEY is not set.")
        self.client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=key)
        self.model = model

    def start(self, system, text, images, tools):
        content = [{"type": "text", "text": text}]
        for p in images:
            mime, data = _b64(p)
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}})
        self.tools = [
            {"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}}
            for t in tools
        ]
        self.messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]

    def step(self) -> Turn:
        import openai

        try:
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=self.messages,
                tools=self.tools,
                tool_choice="auto",
                max_tokens=self.max_tokens,
                # route only to providers that support every parameter sent (tools, images)
                extra_body={"provider": {"require_parameters": True}},
            )
        except openai.APIStatusError as e:
            raise RuntimeError(f"OpenRouter {e.status_code}: {_or_message(e)}") from None
        if getattr(resp, "error", None):  # OpenRouter can return 200 with an error body
            raise RuntimeError(f"OpenRouter: {resp.error}")
        if not resp.choices:
            raise RuntimeError("OpenRouter returned no choices.")
        msg = resp.choices[0].message
        # keep every field (Gemini's reasoning_details must go back for tool calling to work)
        self.messages.append(msg.model_dump(exclude_none=True))
        calls = []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {"__invalid_json__": tc.function.arguments}
            calls.append(ToolCall(tc.id, tc.function.name, args))
        usage = {"input_tokens": getattr(resp.usage, "prompt_tokens", None), "output_tokens": getattr(resp.usage, "completion_tokens", None)}
        return Turn(msg.content or "", calls, done=not calls, usage=usage)

    def add_results(self, results):
        pics = []
        for i, c, e, *rest in results:
            self.messages.append({"role": "tool", "tool_call_id": i, "content": ("ERROR: " if e else "") + c})
            pics += [(i, p) for p in (rest[0] if rest else [])]
        if pics:  # tool messages carry text only here, so images follow in one user message
            content = [{"type": "text", "text": "Images returned by the tool call(s) above, in order: " + ", ".join(i for i, _ in pics)}]
            for _, p in pics:
                m, d = _b64(p)
                content.append({"type": "image_url", "image_url": {"url": f"data:{m};base64,{d}"}})
            self.messages.append({"role": "user", "content": content})


# newest model of each family is suggested first: (label, id prefix, required word, excluded words)
_OR_PICKS = [
    ("Best value (default)", "google/gemini", "flash", ("lite", "image", "tts", "8b", "exp")),
    ("Claude Sonnet", "anthropic/claude", "sonnet", ()),
    ("Claude Opus", "anthropic/claude", "opus", ()),
    ("Gemini Pro", "google/gemini", "pro", ("image", "preview-tts")),
    ("GPT", "openai/gpt-", "", ("mini", "nano", "oss", "audio", "image", "chat", "codex", "search")),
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
    if not any(p["recommended"].startswith("Best value") for p in picks) and picks:
        cheap = min(picks, key=lambda r: r["in_per_m"] + r["out_per_m"])
        picks.remove(cheap)
        picks.insert(0, {**cheap, "recommended": "Best value (default)"})
    rest = sorted((r for r in rows if r["id"] not in {p["id"] for p in picks}), key=lambda r: (r["in_per_m"] + r["out_per_m"] * 0.25, -r["created"]))
    return picks + rest


def fetch_openrouter_models() -> list[dict]:
    import httpx

    r = httpx.get("https://openrouter.ai/api/v1/models", timeout=20)
    r.raise_for_status()
    return openrouter_vision_tool_models(r.json()["data"])


def _or_message(e) -> str:
    try:
        err = e.body.get("error", e.body) if isinstance(e.body, dict) else e.body
        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
    except Exception:
        msg = str(e)
    if e.status_code == 401:
        msg += " (check OPENROUTER_API_KEY)"
    elif e.status_code == 402:
        msg += " (add credits at openrouter.ai/settings/credits)"
    elif e.status_code == 404 and "endpoint" in msg.lower():
        msg += " (this model has no provider that accepts both images and tools; pick another model)"
    return msg


def make_backend(spec: str, api_key: str | None = None) -> Backend:
    """spec: 'anthropic' | 'anthropic:<model>' | 'openrouter:<model>'"""
    provider, _, model = spec.partition(":")
    if provider == "anthropic":
        return AnthropicBackend(model or "claude-opus-5-5", api_key=api_key)
    if provider == "openrouter":
        model = model or os.environ.get("OPENROUTER_MODEL", "")
        if not model:
            try:
                model = fetch_openrouter_models()[0]["id"]  # the best-value pick
            except Exception:
                pass
        if not model:
            raise ValueError("Give an OpenRouter model, e.g. openrouter:google/gemini-2.5-pro, or set OPENROUTER_MODEL in .env")
        return OpenRouterBackend(model, api_key=api_key)
    raise ValueError(f"Unknown backend '{spec}'")
