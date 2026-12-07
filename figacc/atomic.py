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

Before splitting, every sentence of the clause gets a sentence-level tag (ADCC v9 completeness and
atomicity): a heading (N-C-S) or a sentence with no duty (N-C-N) yields no rule (a measuring sentence is
N-C-N and becomes a slot); bundled AND-joined duties (N-A) are split into several rules; a sentence that
only points elsewhere (N-C-R) yields a rule coded N-C-R. Each atomic rule then carries one ADCC code: a
BIM-checkable leaf (CD-*, CG-*, CT-*) or a not-checkable reason (N-S-H human judgement, N-S-P external
process, N-S-D external data, N-C-R content in another clause), with a one-line reason. Conventions:
AND-joined obligations split; a target list joined by "or" (carpet or carpet tile) stays one rule with
several targets; an "or" between ways of complying stays inside one rule as a condition.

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
FORMAT = "figureacc.atomicrules/v3"
ADCC_FILE = Path(__file__).parent / "data" / "adcc_v9.json"
ADCC = json.loads(ADCC_FILE.read_text(encoding="utf-8"))["nodes"]
ADCC_BY = {n["code"]: n for n in ADCC}
# codes an atomic rule can carry: checkable leaves, plus the not-checkable reasons that survive splitting
RULE_CODES = [n["code"] for n in ADCC if n["code"].startswith("C") and n["level"] == 4] + ["N-S-H", "N-S-P", "N-S-D", "N-C-R"]
# sentence-level step (before splitting)
SENTENCE_TAGS = {
    "rule": "states one obligation: becomes one atomic rule",
    "N-A": "bundles several AND-joined obligations: split into several rules",
    "N-C-R": "only points to another clause: a rule coded N-C-R until the reference is inlined",
    "exception": "relaxes a rule: an exception slot of the rules it governs",
    "N-C-N": "no duty of its own (purpose, scope, how to measure): no rule; may be a slot of rules",
    "N-C-S": "heading or title: no rule",
}


def family(code: str) -> str:
    """CD / CG / CT for checkable codes, N-S / N-C for the others."""
    code = code or ""
    return code[:2] if code.startswith("C") else code[:3] if code.startswith("N-") else ""


def is_checkable(code: str) -> bool:
    return bool(code) and code.startswith("C")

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
- adcc {code, reason}: one ADCC v9 code for the rule, with a one-line reason. Use a checkable leaf
  when the model's data, geometry or topology can decide it, else the not-checkable reason:
""" + "\n".join(f"  {c}: {ADCC_BY[c]['label']}: {ADCC_BY[c]['definition'][:160]}" for c in RULE_CODES) + """

Before the rules, tag every sentence of the clause (sentences[], verbatim, in order) with one of:
""" + "\n".join(f"  {k}: {v}" for k, v in SENTENCE_TAGS.items()) + """
and list the ids of the rules it yields or serves. Conventions: obligations joined by AND are split
into separate rules; a list of targets joined by "or" (carpet or carpet tile) stays one rule with
several targets; an "or" between ways of complying stays inside one rule as a condition.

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
            "sentences": {
                "type": "array",
                "items": {"type": "object", "properties": {"quote": _QUOTE, "tag": {"type": "string", "enum": list(SENTENCE_TAGS)}, "rules": {"type": "array", "items": {"type": "string"}}, "note": {"type": "string"}}, "required": ["quote", "tag", "rules"]},
            },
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
                        "adcc": {"type": "object", "properties": {"code": {"type": "string", "enum": RULE_CODES}, "reason": {"type": "string"}}, "required": ["code", "reason"]},
                    },
                    "required": ["id", "title", "obligation_quote", "target", "property", "comparison", "adcc", "figures"],
                },
            },
        },
        "required": ["sentences", "rules"],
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


def split_sentences(text: str) -> list[str]:
    """Rough sentence split for hand tagging (the model returns its own sentences)."""
    t = re.sub(r"\s+", " ", text or "").strip()
    parts = re.split(r"(?<=[.:;])\s+(?=(?:[A-Z(]|\d+\.\s))", t)
    out: list[str] = []
    for p in (p.strip() for p in parts):
        if out and re.fullmatch(r"(?:[A-Z ]+:\s*)?\d+\.|[A-Z ]+:|\(?[a-z0-9]\)", out[-1]):  # "1." or "EXCEPTIONS:" joins the next part
            out[-1] = f"{out[-1]} {p}"
        elif p:
            out.append(p)
    return out


def check(data: dict, clause_text: str, figure_ids: list[str]) -> dict:
    """Flag quotes not found verbatim, pairings to unknown figures and unknown ADCC codes;
    derive `checkable` from the rule's ADCC code."""
    text = _norm(clause_text)
    for r in data.get("rules", []):
        a = r.get("adcc")
        if not isinstance(a, dict):
            a = r["adcc"] = {"code": a or "", "reason": ""}
        a["known"] = a.get("code") in RULE_CODES
        if a.get("code"):
            r["checkable"] = is_checkable(a["code"])
        for e in r.get("exceptions", []):
            if e.get("adcc"):
                e["checkable"] = is_checkable(e["adcc"])
        r["quotes_missing"] = [k for k, q in quotes(r) if _norm(q) not in text]
        for f in r.get("figures", []):
            f["known"] = f.get("figure") in figure_ids
    for s in data.get("sentences", []) or []:
        s["found"] = _norm(s.get("quote")) in text
    data["summary"] = summary(data)
    return data


def summary(data: dict) -> dict:
    rules = data.get("rules", [])
    codes = [((r.get("adcc") or {}).get("code") if isinstance(r.get("adcc"), dict) else r.get("adcc")) or "" for r in rules]
    fam: dict[str, int] = {}
    for c in codes:
        fam[family(c) or "untagged"] = fam.get(family(c) or "untagged", 0) + 1
    sents = data.get("sentences", []) or []
    return {"rules": len(rules), "checkable": sum(1 for c in codes if is_checkable(c)), "not_checkable": sum(1 for c in codes if c and not is_checkable(c)),
            "untagged": sum(1 for c in codes if not c), "by_family": fam, "by_code": {c: codes.count(c) for c in sorted(set(codes)) if c},
            "sentences": len(sents), "sentences_dropped": sum(1 for s in sents if s.get("tag") in ("N-C-S", "N-C-N") and not s.get("rules"))}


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
            data = {"sentences": call.args.get("sentences", []), "rules": call.args.get("rules", []), "usage": turn.usage}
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
        sm = summary(d)
        out.append({"file": p.name, "doc": d.get("doc"), "clause_id": d.get("clause_id"), "title": d.get("clause_title", ""), "status": d.get("status", "draft"), "rules": sm["rules"], "checkable": sm["checkable"], "summary": sm})
    return out


def doc_summary(doc_name: str) -> dict:
    """Counts over every clause of one document that has atomic rules (N/C, family, code)."""
    stem = path_for(doc_name, "x").name.split("__")[0]
    clauses = [c for c in list_all() if c["file"].split("__")[0] == stem]
    tot = {"clauses": len(clauses), "confirmed": sum(1 for c in clauses if c["status"] == "confirmed"), "rules": 0, "checkable": 0, "not_checkable": 0, "untagged": 0, "by_family": {}, "by_code": {}}
    for c in clauses:
        sm = c["summary"]
        for k in ("rules", "checkable", "not_checkable", "untagged"):
            tot[k] += sm[k]
        for key in ("by_family", "by_code"):
            for k, v in sm[key].items():
                tot[key][k] = tot[key].get(k, 0) + v
    tot["clause_list"] = [{"clause_id": c["clause_id"], "title": c["title"], "status": c["status"], **{k: c["summary"][k] for k in ("rules", "checkable", "not_checkable", "by_family")}} for c in clauses]
    return tot
