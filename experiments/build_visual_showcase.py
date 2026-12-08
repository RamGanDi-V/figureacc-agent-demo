"""Stored Visual-check runs for the demo showcase (live LLM calls, run once).

For each showcase case (showcase/cases.json) and each (model, inputs) below, runs the visual
check on the case's sample with the reference elements as targets, and logs it under
showcase/visual/<run id>/ (run.json, prompt, transcript, drawings). The web demo lists these runs
in the Visual check tab and the Showcase card opens them, so nothing is called during the demo.

Usage: python experiments/build_visual_showcase.py [--models m1,m2] [--inputs text+figure,text]
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from figacc.llm import make_backend  # noqa: E402
from figacc.model import Model  # noqa: E402
from figacc.visual import run_visual  # noqa: E402
import text_vs_figure as tvf  # noqa: E402

OUT = ROOT / "showcase" / "visual"


def one(case: dict, model_id: str, inputs: str) -> str:
    item = tvf.load_rule(case["id"])
    m = Model(ROOT / "samples" / case["sample"])
    by_name = {e.Name: e.id() for e in m.ifc.by_type("IfcProduct") if e.Name}
    targets = [by_name[n] for n in case["reference_verdicts"]]
    fig = ROOT / "regulations" / case["figure"]["file"]
    clause = {"id": case["key"], "title": item["title"], "text": item["text"], "task": item["task"], "task_title": item["task_title"],
              "figures": [{"caption": case["figure"]["caption"]}], "figure_paths": [fig]}
    rid = f"showcase-{case['id'].replace('#', '-')}-{model_id.split('/')[-1]}-{inputs.replace('+', '-')}"
    try:
        run = run_visual(m, clause, targets, make_backend("openrouter:" + model_id), OUT, inputs=inputs, first_views=("plan",), run_id=rid)
        got = {v["name"]: v["verdict"] for v in run.result.get("verdicts", [])}
    except Exception as e:  # logged in run.json
        return f"{rid}: ERROR {e}"
    ref = case["reference_verdicts"]
    ok = sum(1 for k, p in ref.items() if got.get(k) == ("pass" if p else "fail"))
    return f"{rid}: {ok}/{len(ref)} match the reference  {got}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="openai/gpt-6.2-sol,google/gemini-3.8-flash")
    ap.add_argument("--inputs", default="text+figure,text")
    a = ap.parse_args()
    cases = json.loads((ROOT / "showcase" / "cases.json").read_text(encoding="utf-8"))
    jobs = [(c, mo, i) for c in cases for mo in a.models.split(",") for i in a.inputs.split(",")]
    with ThreadPoolExecutor(6) as ex:
        for line in ex.map(lambda j: one(*j), jobs):
            print(line, flush=True)


if __name__ == "__main__":
    main()
