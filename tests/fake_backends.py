"""Scripted model backends for tests (no network)."""
from figacc.llm import Backend, Turn, ToolCall
class FigAware(Backend):
    """Reads the datum from the figure: without an image it falls back to the overall width."""
    name = "openrouter"
    def __init__(self, model="fake/figure-aware"): self.model = model
    def start(self, system, text, images, tools):
        datum = "door_face_to_stop" if images or "face of the door" in text else "overall"
        src = "figure" if images else "default"
        self.script = [("select_by_class", {"ifc_class": "IfcDoor", "provenance": [{"arg": "ifc_class", "source": "text", "evidence": "Door openings"}]}),
                       ("measure_width", {"input": "n1", "datum": datum, "provenance": [{"arg": "datum", "source": src, "evidence": "Fig. 404.2.3 dimension from door face to stop" if images else "not stated"}]}),
                       ("check_values", {"input": "n2", "operator": ">=", "threshold": 815, "requirement": "32 in (815 mm) min", "provenance": [{"arg": "threshold", "source": "text", "evidence": "32 inches (815 mm)"}]}),
                       ("submit_rule", {"outputs": ["n3"], "interpretation": "i", "figure_findings": "f", "limitations": ""})]
    def step(self):
        n, a = self.script.pop(0)
        return Turn("", [ToolCall(f"c{len(self.script)}", n, a)], False, {"input_tokens": 1000, "output_tokens": 100})
    def add_results(self, r): pass
