"""Atomic rules: a clause split into single checkable requirements, each paired with the figures
(or figure panels) that support it and the role each figure plays.

An atomic rule is the unit the agent composes a rule graph for, and the unit experiments score.
A language model drafts the split; a person corrects and confirms it in the Documents tab, and
the confirmed file (rules/atomic/<doc>__<clause>.json) is the ground truth.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .llm import Backend

ROOT = Path(__file__).resolve().parents[1]
ATOMIC_DIR = ROOT / "rules" / "atomic"
FORMAT = "figureacc.atomicrules/v1"

# What a figure does for one atomic rule (research design: figure roles).
ROLES = {
    "F1": "redundant: repeats what the text already states (e.g. the same dimension)",
    "F2": "test to geometry: turns a verbal test into a shape or dimensioned layout",
    "F3": "relation: shows a spatial relation the text names only loosely (side, front, beside)",
    "F4": "datum: fixes where a dimension is measured from or to",
    "F5": "region: defines an area or volume that must be clear or provided",
    "F0": "shown but not needed for this rule",
}
KINDS = ["requirement", "exception", "condition", "measurement_method", "definition"]

SYSTEM = """You split building-regulation clauses into atomic rules for automated code compliance checking.

An atomic rule states exactly one checkable requirement: one subject (what it applies to), one
property, one comparison or condition. Split "A and B" requirements; keep exceptions as their own
atomic rules of kind "exception" that name the rule they relax; keep statements that say how to
measure as kind "measurement_method" and attach them to the rules they govern through `governs`.

For every atomic rule, pair the figures that support it. For each pairing give the panel if the
figure has several (e.g. "(a) hinged door"), the role, and one sentence on what the figure adds.
Roles:
""" + "\n".join(f"- {k}: {v}" for k, v in ROLES.items()) + """

`quote` must be copied verbatim from the clause text (it is checked). Do not invent requirements
that are only in the figure; if a figure adds a requirement the text lacks, put it in `figure_only`.
Answer only by calling submit_atomic_rules once."""

TOOL = {
    "name": "submit_atomic_rules",
    "description": "Submit the atomic rules of the clause with their figure pairings.",
    "input_schema": {
        "type": "object",
        "properties": {
            "atoms": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "Short id, e.g. a1, a2."},
                        "kind": {"type": "string", "enum": KINDS},
                        "quote": {"type": "string", "description": "Verbatim span of the clause text."},
                        "statement": {"type": "string", "description": "The rule restated on its own, self-contained."},
                        "applies_to": {"type": "string", "description": "Subject, e.g. 'door openings with swinging doors'."},
                        "governs": {"type": "array", "items": {"type": "string"}, "description": "For exceptions and measurement methods: ids of the rules affected."},
                        "checkable": {"type": "boolean", "description": "Can a BIM model check it (geometry or properties)?"},
                        "figures": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "figure": {"type": "string", "description": "Figure id as given in the prompt."},
                                    "panel": {"type": "string"},
                                    "role": {"type": "string", "enum": list(ROLES)},
                                    "note": {"type": "string"},
                                },
                                "required": ["figure", "role", "note"],
                            },
                        },
                    },
                    "required": ["id", "kind", "quote", "statement", "applies_to", "checkable", "figures"],
                },
            },
            "figure_only": {"type": "array", "items": {"type": "string"}, "description": "Requirements visible only in the figures, if any."},
        },
        "required": ["atoms"],
    },
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def check(data: dict, clause_text: str, figure_ids: list[str]) -> dict:
    """Mark quotes not found in the text and pairings to unknown figures (kept, but flagged)."""
    text = _norm(clause_text)
    for a in data.get("atoms", []):
        a["quote_found"] = bool(a.get("quote")) and _norm(a["quote"]) in text
        for f in a.get("figures", []):
            f["known"] = f.get("figure") in figure_ids
    return data


def draft(backend: Backend, clause: dict, figures: list[dict]) -> dict:
    """clause: {id, title, text}; figures: [{id, caption, path}]. One model call."""
    listing = "\n".join(f"- {f['id']}: {f['caption']} (image {i + 1})" for i, f in enumerate(figures)) or "- none"
    prompt = f"Clause {clause['id']} {clause.get('title', '')}\n\n{clause['text']}\n\nFigures (images attached in this order):\n{listing}"
    backend.start(SYSTEM, prompt, [Path(f["path"]) for f in figures], [TOOL])
    for _ in range(2):
        turn = backend.step()
        call = next((c for c in turn.calls if c.name == TOOL["name"]), None)
        if call:
            data = {"atoms": call.args.get("atoms", []), "figure_only": call.args.get("figure_only", [])}
            data["usage"] = turn.usage
            return check(data, clause["text"], [f["id"] for f in figures])
        if turn.calls:
            backend.add_results([(c.id, "Only submit_atomic_rules is available.", True) for c in turn.calls])
        else:
            break
    raise RuntimeError("The model did not call submit_atomic_rules.")


def path_for(doc_name: str, clause_id: str) -> Path:
    stem = re.sub(r"[^A-Za-z0-9.-]+", "-", Path(doc_name).stem).strip("-") or "doc"
    return ATOMIC_DIR / f"{stem}__{re.sub(r'[^A-Za-z0-9.-]+', '-', clause_id)}.json"


def load(doc_name: str, clause_id: str) -> dict | None:
    p = path_for(doc_name, clause_id)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def save(doc_name: str, clause_id: str, data: dict) -> Path:
    p = path_for(doc_name, clause_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    out = {"format": FORMAT, "doc": doc_name, "clause_id": clause_id, **{k: v for k, v in data.items() if k not in ("format", "doc", "clause_id")}}
    p.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    return p


def list_all() -> list[dict]:
    out = []
    for p in sorted(ATOMIC_DIR.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        out.append({"file": p.name, "doc": d.get("doc"), "clause_id": d.get("clause_id"), "status": d.get("status", "draft"), "atoms": len(d.get("atoms", [])), "checkable": sum(1 for a in d.get("atoms", []) if a.get("checkable"))})
    return out
