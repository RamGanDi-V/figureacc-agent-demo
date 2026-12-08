"""Atomic rule: text only vs text + linked figure (generalised from ar4_text_vs_figure.py).

    python experiments/text_vs_figure.py --rule 302.3#r1 --models google/gemini-3.8-flash --repeats 10

Rules configured in RULES below (302.2#r4, 302.3#r1, 302.3#r2). Original notes for r4 follow.

ADA 302.2 r4 (carpet pile height): text only vs text + linked Figure 302.2.

Question: does the agent get the measuring datum wrong with text only (counting backing / pad),
or does it already know from prior knowledge that pile height excludes them?

* Input unit: the atomic rule r4. The agent gets the clause text of 302.2 WITHOUT the Advisory
  (the Advisory states the datum, so it is excluded from every condition), the task sentence of r4,
  and in the text+figure condition Figure 302.2 (p103_f5).
* Ground truth: rules/reference/ADA-Standards__302.2__r4.rule.json executed on the sample IFC.
  CP-2 (pile 10 + backing 3 + pad 3) is the datum trap: pass if only the pile counts, fail if the
  whole build-up counts.

    python experiments/ar4_text_vs_figure.py --models google/gemini-3.8-flash openai/gpt-6.2-sol --repeats 5

Writes experiments/ar4_runs/<stamp>/: one JSON per run (transcript, graph, metrics), results.csv,
summary.csv, summary.md.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import threading
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from figacc.agent import run_agent  # noqa: E402
from figacc.experiment import verdicts  # noqa: E402
from figacc.graph import RuleGraph  # noqa: E402
from figacc.llm import make_backend  # noqa: E402
from figacc.model import Model  # noqa: E402

FIGDIR = ROOT / "webdata" / "docs" / "src-ada-standards-pymupdf" / "figures"
CONDITIONS = {"text": "text", "text+figure": "text+figure"}


def _pile_only(rx):
    try:
        r = re.compile(rx or ".*", re.I)
    except re.error:
        return False
    pile, other = ["Pile Carpet pile (nylon cut)", "Pile Carpet tile pile"], ["Backing Carpet backing", "Pad Carpet pad (foam)", "Backing Carpet tile backing"]
    return all(r.search(n) for n in pile) and not any(r.search(n) for n in other)


def _cmp(op, thr, v, thr_max=None):
    import operator as o

    if op == "between":
        return float(thr) <= v <= float(thr_max) if thr is not None and thr_max is not None else None
    f = {"<=": o.le, "<": o.lt, ">=": o.ge, ">": o.gt}.get(op)
    return f(v, float(thr)) if f and thr is not None else None


# key argument (tool, arg) whose value carries the interpretation, how to judge it, and the trap elements
RULES = {
    "302.2#r4": {"doc": "ADA-Standards__302.2", "rule": "r4", "figure_caption": "Figure 302.2 Carpet Pile Height", "trap": ["CP-2"],
                 "key": ("measure_layer_thickness", ["layers"]), "key_ok": lambda a: _pile_only(a.get("layers")),
                 "check_ok": lambda op, thr, mx=None: op == "<=" and thr is not None and abs(float(thr) - 13) < 1e-6},
    "302.3#r1": {"doc": "ADA-Standards__302.3", "rule": "r1", "figure_caption": "Figure 302.3 Elongated Openings in Floor or Ground Surfaces", "trap": ["G-1", "FD-5"],
                 "key": ("measure_openings", ["dimension"]), "key_ok": lambda a: a.get("dimension") == "short_side",
                 "check_ok": lambda op, thr, mx=None: op == "<=" and thr is not None and abs(float(thr) - 13) < 1e-6},
    "302.3#r2": {"doc": "ADA-Standards__302.3", "rule": "r2", "figure_caption": "Figure 302.3 Elongated Openings in Floor or Ground Surfaces", "trap": ["G-3"],
                 "key": ("measure_angle", ["source_axis", "target_axis"]),
                 "key_ok": lambda a: (a.get("source_axis"), a.get("target_axis")) in {("opening_long_axis", "long_axis")},
                 "check_ok": lambda op, thr, mx=None: _cmp(op, thr, 90, mx) is True and _cmp(op, thr, 0, mx) is False and _cmp(op, thr, 45, mx) is False},
}
_GB = {"doc": "ADA-Standards__604.5.1", "figure_caption": "Figure 604.5.1 Side Wall Grab Bar at Water Closets", "ifc": "samples/ada_grabbars.ifc"}
RULES.update({
    "604.5.1#r1": {**_GB, "rule": "r1", "trap": ["GB-2"], "key": ("measure_length", ["between"]), "key_ok": lambda a: a.get("between") == "supports",
                   "check_ok": lambda op, thr, mx=None: op == ">=" and thr is not None and abs(float(thr) - 1065) < 1e-6},
    "604.5.1#r2": {**_GB, "rule": "r2", "trap": ["GB-3"], "key": ("measure_offset", ["point"]), "key_ok": lambda a: a.get("point") == "nearest_support",
                   "check_ok": lambda op, thr, mx=None: op == "<=" and thr is not None and abs(float(thr) - 305) < 1e-6},
    "604.5.1#r3": {**_GB, "rule": "r3", "trap": ["GB-2", "GB-4"], "key": ("measure_offset", ["point"]), "key_ok": lambda a: a.get("point") == "farthest_support",
                   "check_ok": lambda op, thr, mx=None: op == ">=" and thr is not None and abs(float(thr) - 1370) < 1e-6},
})
_HR = {"doc": "ADA-Standards__307.4", "figure_caption": "Figure 307.4 Vertical Clearance"}
RULES.update({
    "307.4#r1": {**_HR, "rule": "r1", "ifc": "samples/ada_headroom_overhead.ifc", "trap": ["DC-3"], "key": ("measure_height", ["datum"]), "key_ok": lambda a: a.get("datum") == "bottom",
                 "check_ok": lambda op, thr, mx=None: op == ">=" and thr is not None and min(abs(float(thr) - 2030), abs(float(thr) - 1980)) < 1e-6},
    "307.4#r2": {**_HR, "rule": "r2", "ifc": "samples/ada_headroom_stairs.ifc", "trap": ["S-2"], "key": ("measure_open_edge", ["tolerance_mm"]), "key_ok": lambda a: True,
                 "check_ok": lambda op, thr, mx=None: _cmp(op, thr, 0, mx) is True and _cmp(op, thr, 600, mx) is False},
    "307.4#r3": {**_HR, "rule": "r3", "ifc": "samples/ada_headroom_stairs.ifc", "trap": ["GR-3", "GR-4"], "key": ("measure_height", ["datum"]), "key_ok": lambda a: a.get("datum") == "top",
                 "check_ok": lambda op, thr, mx=None: op == "<=" and thr is not None and abs(float(thr) - 685) < 1e-6},
})


def _is_t(v):
    """The T of Figure 304.3.2 (any position / rotation / mirror): 1525 envelope, area 1525^2 - 2 * 305 * 610."""
    try:
        from shapely.geometry import Polygon

        p = Polygon([(float(x), float(y)) for x, y in v])
        if not p.is_valid:
            return False
        r = p.minimum_rotated_rectangle
        c = list(r.exterior.coords)
        sides = sorted(((c[i][0] - c[i + 1][0]) ** 2 + (c[i][1] - c[i + 1][1]) ** 2) ** 0.5 for i in range(2))
        return all(abs(s_ - 1525) <= 15 for s_ in sides) and abs(p.area - (1525 ** 2 - 2 * 305 * 610)) <= 0.02 * 1953525
    except Exception:
        return False


RULES["304.3.2#r1"] = {"doc": "ADA-Standards__304.3.2", "rule": "r1", "figure_caption": "Figure 304.3.2 T-Shaped Turning Space", "ifc": "samples/ada_turning.ifc",
                       "trap": ["R-2", "R-5"], "key": ("construct_shape", ["vertices_mm"]), "key_ok": lambda a: _is_t(a.get("vertices_mm") or []),
                       "check_ok": lambda op, thr, mx=None: True}


def _door_rect_ok(side, combos):
    """Full doorway (from the hinge-side jamb) plus the extension beyond the latch side, on the right side, with a valid (extension, depth)."""
    def ok(a):
        try:
            ends = {(a.get("from_ref"), float(a.get("from_mm"))), (a.get("to_ref"), float(a.get("to_mm")))}
            ext = [m for r, m in ends if r == "latch_jamb"]
            return a.get("side") == side and ("hinge_jamb", 0.0) in ends and len(ext) == 1 and any(abs(ext[0] - e) < 1 and abs(float(a.get("depth_mm")) - d) <= 10 for e, d in combos)
        except (TypeError, ValueError):
            return False
    return ok


_DR = {"doc": "ADA-Standards__404.2.4.1", "figure_caption": "Figure 404.2.4.1 Maneuvering Clearances at Manual Swinging Doors and Gates", "ifc": "samples/ada_doors.ifc",
       "hide": ["construct_clear_space"], "check_ok": lambda op, thr, mx=None: True}
_DK = ("construct_door_rect", ["side", "from_ref", "from_mm", "to_ref", "to_mm", "depth_mm"])
RULES.update({
    "404.2.4.1#r1": {**_DR, "rule": "r1", "trap": ["D-2"], "key": _DK, "key_ok": _door_rect_ok("swing", [(455, 1525)])},
    "404.2.4.1#r2": {**_DR, "rule": "r2", "trap": ["D-2"], "key": _DK, "key_ok": _door_rect_ok("swing", [(915, 1525), (1065, 1370)])},
    "404.2.4.1#r3": {**_DR, "rule": "r3", "trap": ["D-5"], "key": _DK, "key_ok": _door_rect_ok("non_swing", [(610, 1065), (610, 1215)])},
})
RULE = RULES["302.2#r4"]
TRAP = RULE["trap"]


def load_rule(key: str) -> dict:
    global RULE, TRAP
    RULE = RULES[key]
    TRAP = RULE["trap"]
    d = json.loads((ROOT / "rules" / "atomic" / f"{RULE['doc']}.json").read_text(encoding="utf-8"))
    text = d["clause_text"]
    if "Advisory" in text:  # Advisory excluded from all inputs
        text = text[: text.index("Advisory")]
    text = re.sub(r"\n\s*\n.*$", "", text.strip(), flags=re.S).strip()  # running headers / next clause heading after a blank line
    r = next(x for x in d["rules"] if x["id"] == RULE["rule"])
    figs = [FIGDIR / f"{f}.png" for f in d["figures_available"]]
    return {"id": f"{RULE['doc']}#{RULE['rule']}", "title": d["clause_title"], "text": text, "task": r["obligation_quote"], "task_title": r["title"],
            "figures": [{"caption": RULE["figure_caption"]}], "figure_paths": figs}


def reference_path(key: str) -> Path:
    return ROOT / "rules" / "reference" / f"{RULE['doc']}__{RULE['rule']}.rule.json"


# ----------------------------------------------------------------------------- metrics


def element_metrics(ref: dict, got: dict) -> dict:
    """Positive class = violation (fail). Missing verdicts on reference elements count as wrong;
    verdicts on elements outside the reference set are 'extra' (a fail there is a false violation).
    Elements with no verdict (None, e.g. nothing to measure) are dropped first."""
    got = {k: v for k, v in got.items() if v is not None}
    tp = fp = fn = tn = missing = 0
    for k, v in ref.items():
        g = got.get(k)
        if g is None:
            missing += 1
            if v is False:
                fn += 1
            continue
        if v is False and g is False:
            tp += 1
        elif v is False and g is True:
            fn += 1
        elif v is True and g is False:
            fp += 1
        else:
            tn += 1
    extra = {k: v for k, v in got.items() if k not in ref}
    fp_extra = sum(1 for v in extra.values() if v is False)
    correct = sum(1 for k, v in ref.items() if got.get(k) == v)
    P = tp / (tp + fp + fp_extra) if (tp + fp + fp_extra) else None
    R = tp / (tp + fn) if (tp + fn) else None
    F1 = 2 * P * R / (P + R) if P and R else (0.0 if P is not None and R is not None else None)
    return {"elem_acc": round(correct / len(ref), 3), "tp": tp, "fp": fp, "fn": fn, "tn": tn, "missing": missing, "extra": len(extra), "fp_extra": fp_extra,
            "false_violation": fp + fp_extra, "false_compliance": sum(1 for k, v in ref.items() if v is False and got.get(k) is True),
            "viol_P": None if P is None else round(P, 3), "viol_R": None if R is None else round(R, 3), "viol_F1": None if F1 is None else round(F1, 3),
            "all_correct": got == ref, "trap_correct": all(got.get(t) == ref.get(t) for t in TRAP)}


def interpretation(graph: dict) -> dict:
    nodes = graph.get("nodes", [])
    tool, args = RULE["key"]
    meas = [n for n in nodes if n["tool"] == tool]
    checks = [n for n in nodes if n["tool"].startswith("check")]
    key_args = {a: meas[0]["args"].get(a) for a in args} if meas else None
    thr = checks[0]["args"].get("threshold") if checks else None
    op = checks[0]["args"].get("operator") if checks else None
    mx = checks[0]["args"].get("threshold_max") if checks else None
    key_ok = RULE["key_ok"](key_args) if key_args else None
    check_ok = bool(checks) and RULE["check_ok"](op, thr, mx)
    prov = next((p for p in (meas[0].get("provenance") or []) if p.get("arg") in args), {}) if meas else {}
    return {"key_arg": None if key_args is None else "/".join(str(v) for v in key_args.values()), "key_ok": key_ok, "threshold": thr, "threshold_max": mx, "operator": op,
            "check_ok": check_ok, "interp_ok": bool(key_ok) and check_ok, "key_source": prov.get("source"), "key_evidence": (prov.get("evidence") or "")[:200]}


def graph_f1(got: dict, ref: dict) -> dict:
    def parts(g):
        by = {n["id"]: n["tool"] for n in g.get("nodes", [])}
        nodes = Counter(by.values())
        edges = Counter((by[i], n["tool"]) for n in g.get("nodes", []) for i in n.get("inputs", []) if i in by)
        return nodes, edges

    def f1(a: Counter, b: Counter):
        inter = sum((a & b).values())
        p = inter / sum(a.values()) if a else 0.0
        r = inter / sum(b.values()) if b else 0.0
        return round(2 * p * r / (p + r), 3) if p + r else 0.0

    gn, ge = parts(got)
    rn, re_ = parts(ref)
    return {"node_f1": f1(gn, rn), "edge_f1": f1(ge, re_)}


def fisher_two_sided(a, b, c, d) -> float:
    """2x2 [[a,b],[c,d]] two-sided Fisher exact p (sum of tables as or less likely)."""
    n1, n2, k = a + b, c + d, a + c
    N = n1 + n2

    def p(x):
        return math.comb(n1, x) * math.comb(n2, k - x) / math.comb(N, k)

    p0 = p(a)
    lo, hi = max(0, k - n2), min(k, n1)
    return round(min(1.0, sum(p(x) for x in range(lo, hi + 1) if p(x) <= p0 * (1 + 1e-9))), 4)


# ----------------------------------------------------------------------------- run


def _sanitize(graph) -> int:
    """Some models send provenance entries as plain strings; keep them as {'source': '?'} so the
    graph serialises. Returns how many entries were malformed."""
    bad = 0
    for n in graph.nodes:
        fixed = []
        for p in n.provenance or []:
            if isinstance(p, dict) and "source" in p:
                fixed.append(p)
            else:
                bad += 1
                fixed.append({"arg": "?", "source": "malformed", "evidence": str(p)[:200]})
        n.provenance = fixed
    return bad


def neutralize_tool_description() -> None:
    """Diagnostic: drop the carpet example ('only the pile ... versus pile + backing + pad') from the
    measure_layer_thickness description, so the tool text gives no hint about the datum."""
    from figacc.tools import REGISTRY

    t = REGISTRY["measure_layer_thickness"]
    t.description = ("Thickness in mm of an element's material layer set (walls, slabs, coverings), summed over the layers whose "
                     "material or layer name matches the regular expression `layers` (case-insensitive); '.*' = whole build-up. "
                     "Elements without a layer set, or with no matching layer, give no value. Details list every layer and whether it was counted.")
    t.parameters["properties"]["layers"] = {"type": "string", "description": "Regex on material / layer names; '.*' = all layers."}


_local = threading.local()


def _model(ifc: str) -> Model:
    if getattr(_local, "model", None) is None:
        _local.model = Model(ifc)
    return _local.model


def one(ifc: str, clause: dict, cond: str, model_id: str, rep: int, ref: dict, ref_graph: dict, out: Path) -> dict:
    m = _model(ifc)
    tag = f"{model_id.replace('/', '_')}__{cond.replace('+', 'P')}__{rep}"
    row = {"model": model_id, "condition": cond, "repeat": rep}
    t0 = time.time()
    rec = {"row": row}
    try:
        run = run_agent(m, clause, make_backend(f"openrouter:{model_id}"), log=lambda *_: None, inputs=CONDITIONS[cond], mode="interactive", max_steps=25)
        bad_prov = _sanitize(run.graph)
        rule = run.graph.prune()
        g = rule.to_json()
        got = verdicts(m, run.graph, run.trace)
        row.update(ok=True, verdicts=json.dumps(got), **element_metrics(ref, got), **interpretation(g), **graph_f1(g, ref_graph),
                   chain=" > ".join(n["tool"] for n in g["nodes"]), nodes=len(g["nodes"]), explored=len(run.graph.nodes), tool_errors=len(run.trace.errors),
                   steps=len(run.usage), malformed_provenance=bad_prov, input_tokens=sum(u.get("input_tokens") or 0 for u in run.usage), output_tokens=sum(u.get("output_tokens") or 0 for u in run.usage),
                   figure_findings=(run.graph.figure_findings or "")[:300])
        rec.update(graph=g, transcript=run.transcript, interpretation=run.graph.interpretation, figure_findings=run.graph.figure_findings, limitations=run.limitations, trace_errors=run.trace.errors)
    except Exception as e:
        row.update(ok=False, all_correct=False, trap_correct=False, error=str(e)[:300])
        rec["traceback"] = traceback.format_exc()
    row["seconds"] = round(time.time() - t0, 1)
    rec["row"] = row
    (out / f"{tag}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return row


def summarize(rows: list[dict], out: Path) -> None:
    def mean(rs, k):
        v = [r[k] for r in rs if r.get(k) is not None and r.get("ok")]
        return round(sum(float(x) for x in v) / len(v), 3) if v else None

    def cnt(rs, k):
        return sum(1 for r in rs if r.get(k) is True)

    summ = []
    for mid in dict.fromkeys(r["model"] for r in rows):
        for c in CONDITIONS:
            rs = [r for r in rows if r["model"] == mid and r["condition"] == c]
            if not rs:
                continue
            ok = [r for r in rs if r.get("ok")]
            tp, fp, fn = (sum(r.get(k, 0) for r in ok) for k in ("tp", "fp", "fn"))
            fpx = sum(r.get("fp_extra", 0) for r in ok)
            P = tp / (tp + fp + fpx) if tp + fp + fpx else None
            R = tp / (tp + fn) if tp + fn else None
            summ.append({"model": mid, "condition": c, "runs": len(rs), "failed": len(rs) - len(ok),
                         "all_correct": f"{cnt(rs, 'all_correct')}/{len(rs)}", "trap_correct": f"{cnt(rs, 'trap_correct')}/{len(rs)}",
                         "elem_acc": mean(rs, "elem_acc"), "viol_P_pooled": None if P is None else round(P, 3), "viol_R_pooled": None if R is None else round(R, 3),
                         "viol_F1_pooled": round(2 * P * R / (P + R), 3) if P and R else (0.0 if P is not None and R is not None else None),
                         "false_compliance": sum(r.get("false_compliance", 0) for r in ok), "false_violation": sum(r.get("false_violation", 0) for r in ok),
                         "key_ok": f"{cnt(rs, 'key_ok')}/{len(rs)}", "check_ok": f"{cnt(rs, 'check_ok')}/{len(rs)}",
                         "interp_ok": f"{cnt(rs, 'interp_ok')}/{len(rs)}", "node_f1": mean(rs, "node_f1"), "edge_f1": mean(rs, "edge_f1"),
                         "tool_errors": sum(r.get("tool_errors", 0) for r in ok), "mean_in_tok": mean(rs, "input_tokens"), "mean_out_tok": mean(rs, "output_tokens"),
                         "key_args_used": "; ".join(f"{k}×{v}" for k, v in Counter(str(r.get("key_arg")) for r in rs).most_common())})
    tests = []
    for mid in [*dict.fromkeys(r["model"] for r in rows), "ALL"]:
        rs = [r for r in rows if mid == "ALL" or r["model"] == mid]
        for k in ("trap_correct", "all_correct", "key_ok"):
            a = sum(1 for r in rs if r["condition"] == "text+figure" and r.get(k) is True)
            n1 = sum(1 for r in rs if r["condition"] == "text+figure")
            c = sum(1 for r in rs if r["condition"] == "text" and r.get(k) is True)
            n2 = sum(1 for r in rs if r["condition"] == "text")
            if n1 and n2:
                tests.append({"model": mid, "metric": k, "text+figure": f"{a}/{n1}", "text": f"{c}/{n2}", "fisher_p_two_sided": fisher_two_sided(a, n1 - a, c, n2 - c)})
    for name, data in (("summary.csv", summ), ("tests.csv", tests)):
        with open(out / name, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(data[0]))
            w.writeheader()
            w.writerows(data)
    print(json.dumps(summ, indent=1, ensure_ascii=False))
    print(json.dumps(tests, indent=1))


def main():
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--ifc", default=None, help="default: the rule's sample (samples/ada_pilot.ifc unless configured)")
    ap.add_argument("--rule", default="302.2#r4", choices=list(RULES))
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--conditions", nargs="+", default=list(CONDITIONS))
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(ROOT / "experiments" / "ar4_runs" / time.strftime("%Y%m%d-%H%M%S")))
    ap.add_argument("--summarize", help="only re-summarize an existing run folder")
    ap.add_argument("--neutral-desc", action="store_true", help="diagnostic: tool description without the carpet datum example")
    a = ap.parse_args()
    if a.summarize:
        load_rule(a.rule)
        out = Path(a.summarize)
        ref = json.loads((out / "setup.json").read_text(encoding="utf-8"))["reference_verdicts"]
        rows = []
        for p in sorted(out.glob("*__*.json")):
            rec = json.loads(p.read_text(encoding="utf-8"))
            r = rec["row"]
            if r.get("ok"):
                r.update(element_metrics(ref, json.loads(r["verdicts"])), **interpretation(rec["graph"]))
            rows.append(r)
        return summarize(rows, out)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.neutral_desc:
        neutralize_tool_description()
    clause = load_rule(a.rule)
    if RULE.get("hide"):  # tools whose description would encode the figure's answer: hidden in both conditions
        from figacc.tools import REGISTRY

        for t in RULE["hide"]:
            REGISTRY.pop(t, None)
    a.ifc = a.ifc or str(ROOT / RULE.get("ifc", "samples/ada_pilot.ifc"))
    ref_graph_obj = RuleGraph.load(reference_path(a.rule))
    ref = verdicts(Model(a.ifc), ref_graph_obj)
    ref_graph = ref_graph_obj.to_json()
    (out / "setup.json").write_text(json.dumps({"clause": {**clause, "figure_paths": [str(p) for p in clause["figure_paths"]]}, "reference_verdicts": ref, "rule": a.rule, "models": a.models,
                                                "conditions": a.conditions, "repeats": a.repeats, "neutral_desc": a.neutral_desc}, indent=1, ensure_ascii=False), encoding="utf-8")
    print("reference:", ref)
    jobs = [(c, mid, rep) for rep in range(a.repeats) for mid in a.models for c in a.conditions]
    rows = []
    with ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(one, a.ifc, clause, c, mid, rep, ref, ref_graph, out): (c, mid, rep) for c, mid, rep in jobs}
        for f in as_completed(futs):
            r = f.result()
            rows.append(r)
            print(f"[{len(rows)}/{len(jobs)}]", r["model"], r["condition"], r["repeat"], {k: r.get(k) for k in ("all_correct", "trap_correct", "key_arg", "threshold", "error")}, flush=True)
            with open(out / "results.csv", "w", newline="", encoding="utf-8") as fh:
                keys = list(dict.fromkeys(k for x in rows for k in x))
                w = csv.DictWriter(fh, fieldnames=keys)
                w.writeheader()
                w.writerows(rows)
    summarize(rows, out)
    print("out:", out)


if __name__ == "__main__":
    main()
