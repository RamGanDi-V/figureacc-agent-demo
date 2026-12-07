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


def _b64(path: Path) -> tuple[str, str]:
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    return mime, base64.standard_b64encode(path.read_bytes()).decode()


class Backend:
    name = "base"

    def start(self, system: str, text: str, images: list[Path], tools: list[dict]) -> None: ...

    def step(self) -> Turn: ...

    def add_results(self, results: list[tuple[str, str, bool]]) -> None:
        """results: (tool_call_id, content, is_error)"""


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
        self.messages.append(
            {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": i, "content": c, "is_error": e} for i, c, e in results],
            }
        )


class OpenRouterBackend(Backend):
    name = "openrouter"

    def __init__(self, model: str, api_key: str | None = None):
        from openai import OpenAI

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
        resp = self.client.chat.completions.create(model=self.model, messages=self.messages, tools=self.tools, tool_choice="auto")
        msg = resp.choices[0].message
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
        for i, c, e in results:
            self.messages.append({"role": "tool", "tool_call_id": i, "content": ("ERROR: " if e else "") + c})


def make_backend(spec: str, api_key: str | None = None) -> Backend:
    """spec: 'anthropic' | 'anthropic:<model>' | 'openrouter:<model>'"""
    provider, _, model = spec.partition(":")
    if provider == "anthropic":
        return AnthropicBackend(model or "claude-opus-5-5", api_key=api_key)
    if provider == "openrouter":
        if not model:
            raise ValueError("Give an OpenRouter model, e.g. openrouter:google/gemini-2.5-pro")
        return OpenRouterBackend(model, api_key=api_key)
    raise ValueError(f"Unknown backend '{spec}'")
