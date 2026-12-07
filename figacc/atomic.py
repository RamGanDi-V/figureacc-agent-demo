"""Atomic rules: a clause split into its obligations, one atomic rule per obligation.

A sentence that only says how to measure ("clear width is measured between the face of the door and
the stop") or only relaxes a rule (an exception) is not a rule of its own: it is a slot of the rule
it governs. Each atomic rule has these slots:

  target          what it applies to                          "door openings"
  property        what is checked                             "clear width"
  comparison      operator, threshold(s), unit                >= 815 mm
  measurement     how the property is measured: the text       "measured between the face of the door
                  sentence and/or figure panels (role F4)       and the stop" + Fig. 404.2.3 (a)(b)(c)
  applicability   condition limiting where it applies         "openings more than 610 mm deep"
  exceptions      each with its own quote, effect, checkable flag and ADCC code
  figures         every figure pairing, with the slot it informs and its role F0-F5

The agent always gets the whole clause (text + figures) and is asked to check one rule
(its obligation sentence); scoring is per rule against rules/reference/<doc>__<clause>__<rule>.rule.json.
A language model drafts the split; a person corrects and confirms it in the Documents tab.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .llm import Backend

ROOT = Path(__file__).resolve().parents[1]
ATOMIC_DIR = ROOT / "rules" / "atomic"
FORMAT = "figureacc.atomicrules/v2"

# What a figure does for one rule (research design: figure roles).
ROLES = {
    "F1": "redundant: repeats what the text already states (e.g. the same dimension)",
    "F2": "test to geometry: turns a verbal test into a shape or dimensioned layout",
    "F3": "relation: shows a spatial relation the text names only loosely (side, front, beside)",
    "F4": "datum: fixes where a dimension is measured from or to",
    "F5": "region: defines an area or volume that must be clear or provided",
    "F0": "shown but not needed for this rule",
}
SLOTS = ["measurement", "applicability", "target", "comparison", "exception", "other"]
OPERATORS = [">=", "<=", ">", "<", "between", "==", "exists", "none"]

SYSTEM = """You split building-regulation clauses into atomic rules for automated code compliance checking.

One atomic rule = one obligation: one target, one property, one comparison. Sentences that only
define how to measure a property are NOT rules: put them in the `measurement` slot of every rule
they govern. Exceptions are NOT rules: attach them to the rules they relax. Conditions such as
"openings more than 24 inches deep" go in `applicability`.

Slots of each rule:
- obligation_quote: the sentence (verbatim) that states the duty
- target, property, comparison {operator, threshold, threshold_max, unit}
- measurement {quote (verbatim, or ""), convention (one line), applies_to (e.g. "swinging doors")}
- applicability {quote, condition}
- exceptions [{id, quote, effect, checkable}]
- figures [{figure, panel, slot, role, note}]: slot = which slot the figure informs
  (measurement, applicability, target, comparison, exception, other); role:
""" + "\n".join(f"  {k}: {v}" for k, v in ROLES.items()) + """
- checkable: can a BIM model check it (geometry or properties)?

All quotes must be copied verbatim from the clause text (they are checked). If a figure adds
something the text lacks (e.g. how to measure sliding doors), say so in the pairing's note.
Answer only by calling submit_atomic_rules once."""

_QUOTE = {"type": "string", "description": "Verbatim span of the clause text, or empty."}
TOOL = {
    "name": "submit_atomic_rules",
    "description": "Submit the atomic rules of the clause.",
    "input_schema": {
        "type": "object",
        "properties": {
            "rules": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "r1, r2, ..."},
                        "title": {"type": "string"},
                        "obligation_quote": _QUOTE,
                        "target": {"type": "string"},
                        "property": {"type": "string"},
                        "comparison": {"type": "object", "properties": {"operator": {"type": "string", "enum": OPERATORS}, "threshold": {"type": "number"}, "threshold_max": {"type": "number"}, "unit": {"type": "string"}}, "required": ["operator"]},
                        "measurement": {"type": "object", "properties": {"quote": _QUOTE, "convention": {"type": "string"}, "applies_to": {"type": "string"}}},
                        "applicability": {"type": "object", "properties": {"quote": _QUOTE, "condition": {"type": "string"}}},
                        "exceptions": {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "string"}, "quote": _QUOTE, "effect": {"type": "string"}, "checkable": {"type": "boolean"}}, "required": ["id", "quote", "effect", "checkable"]}},
                        "figures": {"type": "array", "items": {"type": "object", "properties": {"figure": {"type": "string"}, "panel": {"type": "string"}, "slot": {"type": "string", "enum": SLOTS}, "role": {"type": "string", "enum": list(ROLES)}, "note": {"type": "string"}}, "required": ["figure", "slot", "role", "note"]}},
                        "checkable": {"type": "boolean"},
                    },
                    "required": ["id", "title", "obligation_quote", "target", "property", "comparison", "checkable", "figures"],
                },
            },
        },
        "required": ["rules"],
    },
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def quotes(rule: dict) -> list[tuple[str, str]]:
    """(slot, quote) pairs of a rule."""
    out = [("obligation", rule.get("obligation_quote", ""))]
    out.append(("measurement", (rule.get("measurement") or {}).get("quote", "")))
    out.append(("applicability", (rule.get("applicability") or {}).get("quote", "")))
    out += [(f"exception {e.get('id', '')}", e.get("quote", "")) for e in rule.get("exceptions", [])]
    return [(k, q) for k, q in out if q]


def check(data: dict, clause_text: str, figure_ids: list[str]) -> dict:
    """Flag quotes not found verbatim in the clause text and pairings to unknown figures."""
    text = _norm(clause_text)
    for r in data.get("rules", []):
        r["quotes_missing"] = [k for k, q in quotes(r) if _norm(q) not in text]
        for f in r.get("figures", []):
            f["known"] = f.get("figure") in figure_ids
    return data


def without(text: str, quote: str) -> str:
    """Clause text with one quoted sentence removed (whitespace-insensitive)."""
    words = [re.escape(w) for w in quote.split()]
    return re.sub(r"\s+".join(words), "", text, count=1, flags=re.I) if words else text


def draft(backend: Backend, clause: dict, figures: list[dict]) -> dict:
    """clause: {id, title, text}; figures: [{id, caption, path}]. One model call."""
    listing = "\n".join(f"- {f['id']}: {f['caption']} (image {i + 1})" for i, f in enumerate(figures)) or "- none"
    prompt = f"Clause {clause['id']} {clause.get('title', '')}\n\n{clause['text']}\n\nFigures (images attached in this order):\n{listing}"
    backend.start(SYSTEM, prompt, [Path(f["path"]) for f in figures], [TOOL])
    for _ in range(2):
        turn = backend.step()
        call = next((c for c in turn.calls if c.name == TOOL["name"]), None)
        if call:
            data = {"rules": call.args.get("rules", []), "usage": turn.usage}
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
        rules = d.get("rules", [])
        out.append({"file": p.name, "doc": d.get("doc"), "clause_id": d.get("clause_id"), "status": d.get("status", "draft"), "rules": len(rules), "checkable": sum(1 for r in rules if r.get("checkable"))})
    return out
